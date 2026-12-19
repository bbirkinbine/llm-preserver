"""The ADR 0005 result envelope: one result object, two renderings.

Every agent-first command builds one :class:`CommandResult`. Its
``to_json()`` is the ``--json`` document; the human text is rendered
from the same object by the CLI. ``ok`` and ``fault_domain`` derive from
the exit code, so they cannot disagree with it.

ADR 0005 rule 9: no rendering carries a URL with userinfo.
:func:`redact_userinfo` runs over every string at render time, so a
message built from untrusted text (git's stderr, a refused URL) cannot
leak a credential even if the code that built it forgot to scrub.
"""

import json
import re
import shlex
from collections.abc import Callable
from dataclasses import dataclass, field

from llm_preserver.render import clean_text

FAULT_DOMAINS: dict[int, str] = {
    0: "success",
    1: "archive-usage",
    2: "user-input",
    3: "local-environment",
    4: "hub-side",
    5: "integrity",
    130: "interrupted",
    129: "terminated",
    143: "terminated",
}
"""Exit code -> fault domain: the Domain column of ``docs/cli.md``'s
exit-code table, lowercased and hyphenated (spec 0031 plan read-back)."""

UNKNOWN_DOMAIN = "unknown"

# scheme://userinfo@ -> scheme://***@ . Greedy to the *last* '@' before
# whitespace: a malformed password may itself hold '@', '/', or quotes,
# and redacting a little too much is the safe direction.
_USERINFO = re.compile(r"(?P<scheme>[A-Za-z][A-Za-z0-9+.\-]*://)[^\s]*@")
REDACTED_USERINFO = "***"

# The same, stopping at the host: an '@' after the first '/', '?' or '#' is
# part of the URL (``.../repo.git@<commit>``), not a login.
_LOGIN = re.compile(r"(?P<scheme>[A-Za-z][A-Za-z0-9+.\-]*://)[^\s/?#]*@")


@dataclass(frozen=True)
class Stored:
    """A value the archive holds verbatim, such as a recipe, inside ``data``.

    A login in front of a URL's host is still replaced, but an ``@`` later
    in the URL is kept: the broad rule, made for text like git's stderr,
    would turn ``git+https://host/o/r.git@<commit>`` into another command.

    Attributes:
        value: The stored value, JSON-serializable.
    """

    value: object


def redact_userinfo(text: str) -> str:
    """Replace the userinfo of every URL in ``text`` with ``***``.

    The rest of each URL is kept, so a human still learns which repo a
    message is about. Text without userinfo is returned unchanged.
    """
    return _USERINFO.sub(lambda match: f"{match['scheme']}{REDACTED_USERINFO}@", text)


def fault_domain_for(exit_code: int) -> str:
    """The envelope's ``fault_domain`` for ``exit_code``."""
    return FAULT_DOMAINS.get(exit_code, UNKNOWN_DOMAIN)


@dataclass(frozen=True)
class NextCommand:
    """One follow-up or recovery command (ADR 0005 rule 3).

    Attributes:
        argv: The command as an argument vector, run without re-quoting.
        why: One line saying what running it achieves.
    """

    argv: list[str]
    why: str

    @property
    def shell(self) -> str:
        """The pasteable rendering: shell-quoted, control characters replaced."""
        return clean_text(shlex.join(self.argv), single_line=True)

    def to_dict(self) -> dict[str, object]:
        """``{argv, shell, why}``, as the envelope carries it."""
        return {"argv": list(self.argv), "shell": self.shell, "why": self.why}


@dataclass
class CommandResult:
    """The outcome of one command run, rendered as human text or JSON.

    Attributes:
        schema: ``llm-preserver.<command>/<version>``.
        exit_code: The process exit code.
        message: One-line summary; the same text the human sees.
        data: Command-specific fields (JSON-serializable values).
        next: Follow-up or recovery commands.
    """

    schema: str
    exit_code: int
    message: str
    data: dict[str, object] = field(default_factory=dict)
    next: list[NextCommand] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        """True exactly when the exit code is 0."""
        return self.exit_code == 0

    @property
    def fault_domain(self) -> str:
        """The fault domain the exit code names."""
        return fault_domain_for(self.exit_code)

    def to_dict(self) -> dict[str, object]:
        """The envelope as a dict, every string scrubbed of URL userinfo."""
        envelope: dict[str, object] = {
            "schema": self.schema,
            "ok": self.ok,
            "exit_code": self.exit_code,
            "fault_domain": self.fault_domain,
            "message": self.message,
            "data": self.data,
            "next": [step.to_dict() for step in self.next],
        }
        return {key: redact_value(item) for key, item in envelope.items()}

    def to_json(self) -> str:
        """The single ``--json`` document: ASCII-only, no ANSI, one line."""
        return json.dumps(self.to_dict(), ensure_ascii=True, sort_keys=False)


def redact_value(value: object) -> object:
    """``value`` with every nested string scrubbed of URL userinfo.

    :func:`redact_userinfo`, or the narrower rule inside a :class:`Stored`.
    """
    if isinstance(value, Stored):
        return _scrubbed(value.value, redact_login)
    return _scrubbed(value, redact_userinfo)


def redact_login(text: str) -> str:
    """:func:`redact_userinfo` for stored text: an ``@`` after a URL's host is kept."""
    return _LOGIN.sub(lambda match: f"{match['scheme']}{REDACTED_USERINFO}@", text)


def _scrubbed(value: object, scrub: Callable[[str], str]) -> object:
    if isinstance(value, Stored):
        return redact_value(value)
    if isinstance(value, str):
        return scrub(value)
    if isinstance(value, dict):
        return {str(key): _scrubbed(item, scrub) for key, item in value.items()}
    if isinstance(value, list | tuple):
        return [_scrubbed(item, scrub) for item in value]
    return value


def event_line(event: str, fields: dict[str, object]) -> str:
    """One stderr JSON line for a progress or warning event (ADR 0005 rule 2)."""
    payload = {key: redact_value(item) for key, item in {"event": event, **fields}.items()}
    return json.dumps(payload, ensure_ascii=True)
