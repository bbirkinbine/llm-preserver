"""Synthetic credentials for the secret-scan tests (spec 0033 criterion 5).

Every value here is built at runtime from a deterministic generator, so
no credential-shaped literal sits in the source: the repo's ``gitleaks``
and ``detect-private-key`` pre-commit hooks scan test files too. Never
paste a real token here, and never spell a whole token or a whole PEM
header as one literal.

Shapes follow the spec's ``## External references`` (retrieved
2026-12-11): GitHub ``ghp_``/``github_pat_``/``gho_``/``ghu_``/``ghs_``
(including the stateless ``ghs_<appid>_<jwt>`` form)/``ghr_``; Hugging
Face ``hf_``/``hf_oauth_``/``api_org_``; OpenAI ``sk-proj-``/
``sk-svcacct-``/``sk-admin-`` and legacy ``sk-`` with the marker in the
middle; Anthropic ``sk-ant-api03-``/``sk-ant-admin01-``; AWS
``AKIA``/``ASIA`` plus 16 of ``[A-Z2-7]``; RFC 7468 private-key blocks.
No ``llm_preserver`` import (the ``*_shapes.py`` convention).
"""

import string

LETTERS = string.ascii_letters
ALNUM = string.ascii_letters + string.digits
URLSAFE = ALNUM + "_-"
AWS_ALPHABET = string.ascii_uppercase + "234567"
OPENAI_MARKER = "T3Blbk" + "FJ"
PRIV = "PRIVATE" + " " + "KEY"


def chars(length: int, alphabet: str = ALNUM, seed: int = 0) -> str:
    """``length`` characters from ``alphabet``, deterministic and well mixed.

    With :data:`ALNUM` and ``length >= 16`` the result holds both
    letters and digits, which the generic-assignment rule requires.
    """
    return "".join(alphabet[(i * 7 + seed * 13 + 3) % len(alphabet)] for i in range(length))


def jwt_like(seed: int = 0) -> str:
    """Three base64url segments joined by dots, as a JWT is."""
    head = "ey" + "J" + chars(30, URLSAFE, seed)
    payload = "ey" + "J" + chars(60, URLSAFE, seed + 1)
    return f"{head}.{payload}.{chars(43, URLSAFE, seed + 2)}"


def tokens() -> dict[str, str]:
    """One synthetic value per prefix-recognisable kind, keyed by a test id."""
    return {
        "hf": "hf" + "_" + chars(34, LETTERS, 1),
        "hf-oauth": "hf" + "_oauth_" + chars(34, ALNUM, 2),
        "hf-org": "api" + "_org_" + chars(34, LETTERS, 3),
        "github-classic": "gh" + "p_" + chars(36, ALNUM, 4),
        "github-fine-grained": "github" + "_pat_" + chars(22, ALNUM, 5) + "_" + chars(59, ALNUM, 6),
        "github-oauth": "gh" + "o_" + chars(36, ALNUM, 7),
        "github-app-user": "gh" + "u_" + chars(36, ALNUM, 8),
        "github-installation": "gh" + "s_" + chars(36, ALNUM, 9),
        "github-installation-stateless": "gh" + "s_" + "3141592" + "_" + jwt_like(10),
        "github-refresh": "gh" + "r_" + chars(36, ALNUM, 11),
        "openai-project": "sk-"
        + "proj-"
        + chars(74, URLSAFE, 12)
        + OPENAI_MARKER
        + chars(74, URLSAFE, 13),
        "openai-service-account": "sk-"
        + "svcacct-"
        + chars(58, URLSAFE, 14)
        + OPENAI_MARKER
        + chars(58, URLSAFE, 15),
        "openai-admin": "sk-"
        + "admin-"
        + chars(58, URLSAFE, 16)
        + OPENAI_MARKER
        + chars(58, URLSAFE, 17),
        "openai-legacy": "sk-" + chars(20, ALNUM, 18) + OPENAI_MARKER + chars(20, ALNUM, 19),
        "anthropic": "sk-" + "ant-api03-" + chars(93, URLSAFE, 20) + "AA",
        "anthropic-admin": "sk-" + "ant-admin01-" + chars(93, URLSAFE, 21) + "AA",
        "aws-access-key": "AK" + "IA" + chars(16, AWS_ALPHABET, 22),
        "aws-temporary-key": "AS" + "IA" + chars(16, AWS_ALPHABET, 23),
    }


def generic_value(seed: int = 30) -> str:
    """A 24-character opaque value mixing letters and digits."""
    return chars(24, ALNUM, seed)


def pem_block(label: str, seed: int = 40) -> str:
    """An RFC 7468 block (``-----BEGIN <label>-----`` ... END), four body lines."""
    dashes = "-" * 5
    body = "\n".join(chars(64, ALNUM + "+/", seed + n) for n in range(4))
    return f"{dashes}BEGIN {label}{dashes}\n{body}\n{dashes}END {label}{dashes}"


PEM_LABELS = [PRIV, f"ENCRYPTED {PRIV}", f"RSA {PRIV}", f"OPENSSH {PRIV}", f"EC {PRIV}"]


def fragments(value: str, size: int = 8) -> list[str]:
    """Every ``size``-character slice of ``value``'s body (after its first 4).

    A finding must carry none of the value, not even a redacted prefix
    or suffix, so the tests look for any run of the body.
    """
    body = value[4:]
    return [body[i : i + size] for i in range(0, max(len(body) - size, 0) + 1, size)]


def leaked(text: str, value: str) -> list[str]:
    """The parts of ``value`` that appear in ``text`` (empty when none do)."""
    return [part for part in [value, *fragments(value)] if part and part in text]
