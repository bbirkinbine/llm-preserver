"""Scan the launch line and note for credentials (spec 0033 criterion 5).

A pairing is immutable and cannot be removed, so a token pasted into a
launch line or a note would stay in the archive for good.
:func:`scan_text` finds one before anything is written. It is a guard
against pasting a token, not a credential detector: it covers
high-confidence shapes only (scope cut 2026-12-11).

Text is normalized into logical lines (:mod:`.secret_lines`):
backslash-newline continuations are joined and quoting is removed, so
a value split by shell syntax is still seen whole. Then these rules run
on each logical line:

* prefix rules (:mod:`.secret_patterns`): Hugging Face, GitHub,
  OpenAI, Anthropic and AWS token formats, and PEM private key blocks;
* ``Authorization: Bearer <value>`` with a non-trivial value;
* a secret-named key with a non-trivial value, in ``KEY=VALUE``,
  ``--flag=VALUE`` or ``--flag VALUE`` form.

A key is a secret name when it *is* one, not when it merely contains a
secret word: its last segment (split on ``_``, ``.``, ``-`` and
camelCase boundaries) is ``token``, ``secret``, ``apikey`` or a
password word, or its last two segments are ``api key``, ``secret
key`` or ``access key``. So ``HF_TOKEN``, ``--api-key``,
``client_secret`` and ``password`` are secret names; ``--tokenizer``
and ``--max-tokens`` are not.

A non-trivial value is at least :data:`MIN_VALUE_LENGTH` characters of
``[A-Za-z0-9._~+/=-]`` holding both a letter and a digit. ``$VAR`` and
``${VAR}`` are references, not values; a shell default
(``${VAR:-v}``, ``${VAR-v}``, ``${VAR:=v}``, ``${VAR:+v}``) is judged
by its literal ``v``. There is no placeholder list:
``YOUR_API_KEY_HERE`` passes only because it holds no digit.

A finding names the input, the physical line the secret starts on, and
the kind of rule; it never holds the value.
"""

import re
from collections.abc import Iterator
from dataclasses import dataclass

from .secret_lines import logical_lines
from .secret_patterns import PREFIX_PATTERNS, SecretPattern

__all__ = ["MIN_VALUE_LENGTH", "SecretFinding", "is_secret_name", "non_trivial", "scan_text"]

MIN_VALUE_LENGTH = 16
"""Shorter values are not treated as secrets."""

KEYED_KIND = "a credential-like value assigned to a secret-named key"
"""The kind the key rule reports."""

_VALUE = re.compile(r"[A-Za-z0-9._~+/=-]+")
_REFERENCE_DEFAULT = re.compile(r"\$\{[A-Za-z_][A-Za-z0-9_]*:?[-=+](?P<default>[^}]*)\}")

_KEY_CHARS = "A-Za-z0-9_.-"
_ASSIGNMENT = re.compile(
    rf"(?<![{_KEY_CHARS}])(?=(?P<key>-{{0,2}}[A-Za-z_][{_KEY_CHARS}]*)(?P<sep>[ \t]*=[ \t]*))"
)
_FLAG_SPACE = re.compile(
    rf"(?<![{_KEY_CHARS}])(?=(?P<key>--?[A-Za-z][{_KEY_CHARS}]*)(?P<sep>[ \t]+))"
)
_BEARER = re.compile(r"(?<![A-Za-z0-9])authorization[ \t]*:[ \t]*bearer[ \t]+", re.IGNORECASE)

_SEGMENT_SPLIT = re.compile(r"[_.-]+")
_CAMEL = re.compile(r"(?<=[a-z])(?=[A-Z])")
_SECRET_LAST = frozenset({"token", "secret", "apikey", "password", "passwd", "pass", "passphrase"})
_SECRET_LAST_TWO = frozenset({("api", "key"), ("secret", "key"), ("access", "key")})


@dataclass(frozen=True)
class SecretFinding:
    """One credential-shaped value found in an input; never the value itself.

    Attributes:
        input: The input's name as given to :func:`scan_text`.
        line: The 1-based physical line the value starts on (a key
            block's BEGIN line).
        kind: What it looks like, e.g. ``"a GitHub token"``.
    """

    input: str
    line: int
    kind: str

    def __str__(self) -> str:
        """``<input> line <N>: <kind>``."""
        return f"{self.input} line {self.line}: {self.kind}"


def scan_text(input_name: str, text: str) -> list[SecretFinding]:
    """Every line of ``text`` that holds a credential-shaped value.

    Args:
        input_name: How a refusal names the input (``--launch``,
            ``--note``, or a launch file's path as given).
        text: The input's text.

    Returns:
        At most one finding per physical line, in line order.
    """
    found: dict[int, SecretFinding] = {}
    for logical in logical_lines(text):
        for position, kind in _matches(logical.text):
            line = logical.line_at(position)
            found.setdefault(line, SecretFinding(input_name, line, kind))
    return [found[line] for line in sorted(found)]


def is_secret_name(key: str) -> bool:
    """True when ``key`` names a secret, not merely contains a secret word.

    ``HF_TOKEN``, ``client_secret``, ``clientSecret``, ``--api-key`` and
    ``DB_PASSWORD`` are secret names; ``--tokenizer``,
    ``tokenizer_class`` and ``--max-tokens`` are not.
    """
    parts = [part for part in _SEGMENT_SPLIT.split(_CAMEL.sub("_", key).lower()) if part]
    if not parts:
        return False
    if parts[-1] in _SECRET_LAST:
        return True
    return len(parts) >= 2 and (parts[-2], parts[-1]) in _SECRET_LAST_TWO


def non_trivial(value: str) -> bool:
    """True for a value long and mixed enough to be a credential.

    At least :data:`MIN_VALUE_LENGTH` characters, holding both a letter
    and a digit, and not a ``$`` reference.
    """
    return (
        len(value) >= MIN_VALUE_LENGTH
        and not value.startswith("$")
        and any(char.isascii() and char.isalpha() for char in value)
        and any(char.isdigit() for char in value)
    )


def _matches(text: str) -> Iterator[tuple[int, str]]:
    """``(position, kind)`` for every rule that fires on one logical line."""
    lowered = text.lower()
    for pattern in PREFIX_PATTERNS:
        if _hinted(pattern, lowered):
            for match in pattern.regex.finditer(text):
                yield match.start(), pattern.kind
    if "bearer" in lowered:
        for match in _BEARER.finditer(text):
            if _secret_value_at(text, match.end()):
                yield match.start(), "an Authorization Bearer value"
    if "=" in text:
        yield from _keyed(_ASSIGNMENT, text)
    if "-" in text:
        yield from _keyed(_FLAG_SPACE, text)


def _hinted(pattern: SecretPattern, lowered: str) -> bool:
    return any(hint in lowered for hint in pattern.hints) if pattern.hints else True


def _keyed(regex: re.Pattern[str], text: str) -> Iterator[tuple[int, str]]:
    for match in regex.finditer(text):
        if is_secret_name(match["key"]) and _secret_value_at(text, match.end("sep")):
            yield match.start(), KEYED_KIND


def _secret_value_at(text: str, start: int) -> bool:
    """True when the literal value that begins at ``text[start]`` is non-trivial.

    A ``${VAR<op>default}`` is judged by its default; a ``$VAR`` or
    ``${VAR}`` is no value, nor is a value starting with ``-`` (the
    next flag).
    """
    reference = _REFERENCE_DEFAULT.match(text, start)
    if reference is not None:
        return _secret_value_at(reference["default"], 0)
    if text.startswith("$", start):
        return False
    match = _VALUE.match(text, start)
    return match is not None and not match[0].startswith("-") and non_trivial(match[0])
