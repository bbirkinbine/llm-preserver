"""``PAIRING.md``: the human-readable view of ``pairing.json`` (spec 0033 7).

Generated from :class:`~llm_preserver.pairings.models.PairingFile` and
never read back. The launch line and the note go in code fences longer
than any backtick run inside them, so no launch line can close its own
fence. Every shown string passes through ``clean_text`` first.
"""

import re

from llm_preserver.render import clean_text

from .models import PairingFile

_BACKTICK_RUN = re.compile(r"`+")


def render_pairing_md(pairing: PairingFile) -> str:
    """The full ``PAIRING.md`` text for ``pairing``."""
    created = pairing.model_dump(mode="json", include={"created_at"})["created_at"]
    lines = [
        f"# Pairing {_one(pairing.id)}",
        "",
        "Generated from `pairing.json` (the source of truth); do not edit.",
        "",
        f"- Model: {_one(pairing.model_id)}",
        f"- Recorded: {created}",
        f"- Engine: {_one(pairing.engine.target)} @ {pairing.engine.pin}",
    ]
    lines += [f"- Depends: {_one(ref.target)} @ {ref.pin}" for ref in pairing.depends]
    lines.append(f"- Dirty checkout: {'yes' if pairing.dirty else 'no'}")
    lines += ["", "## Model files", "", "| Role | File | SHA-256 |", "| --- | --- | --- |"]
    lines += [
        f"| {paired.role} | {_cell(paired.ref.target)} | {paired.ref.pin} |"
        for paired in pairing.files
    ]
    lines += _block("Launch line", pairing.launch)
    lines += _block("Note", pairing.note)
    stored = ([pairing.patch] if pairing.patch is not None else []) + list(pairing.copies)
    if stored:
        lines += ["", "## Stored files", ""]
        lines += [
            f"- {_one(item.name)} ({item.size} bytes, sha256 {item.sha256})" for item in stored
        ]
    return "\n".join(lines) + "\n"


def _block(title: str, text: str | None) -> list[str]:
    if text is None:
        return []
    shown = clean_text(text)
    longest = max((len(run) for run in _BACKTICK_RUN.findall(shown)), default=0)
    fence = "`" * max(3, longest + 1)
    return ["", f"## {title}", "", fence, shown, fence]


def _one(text: str) -> str:
    return clean_text(text, single_line=True)


def _cell(text: str) -> str:
    return _one(text).replace("|", "\\|")
