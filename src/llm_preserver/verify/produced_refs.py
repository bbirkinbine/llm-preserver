"""``verify``'s check of a reference to a produced version's file (specs 0036, 0037).

A recipe input (spec 0036 criterion 18) and a pairing's produced file
(spec 0037 criterion 9) pin the same two things: the file, by its
SHA-256 (a ``model-file`` reference, target
``@NAMESPACE/NAME/v<N>/PATH``), and its version, by the version's recipe
SHA-256 (a ``produced`` reference). Both are checked here, through
:func:`~llm_preserver.produced.chain_inputs.check_produced_input`, the
resolver ``admit`` and ``pair add`` use: the version must exist with a
readable record, its recipe must still hash to the SHA-256 its record
holds, and the file must be in the record and on disk at its recorded
size. Then the pins: the record's SHA-256 for the file, and the
version's recipe SHA-256, must equal what the reference pins. A version
whose record or recipe needs a newer reader is a "not checked" note,
never a problem. Read-only.
"""

from dataclasses import dataclass, field
from pathlib import Path

from llm_preserver.pairings.problems import Findings
from llm_preserver.produced.chain_inputs import InputVersionNewerError, check_produced_input
from llm_preserver.references import Reference

_UPGRADE = "; upgrade llm-preserver to read it"
"""The remedy the newer-version error ends with; each caller words its own."""


@dataclass
class RefOutcome:
    """What checking one produced reference found.

    Attributes:
        problems: What failed, each prefixed with the reference's name.
        notes: Information that is not a problem (the version needs a
            newer reader, so it was not checked).
        newer: True when the version's record or recipe needs a newer
            reader than this tool; nothing was checked, and ``notes``
            says which file's schema. ``pair test`` stops at exit 1 on
            this alone, never on any other note.
    """

    problems: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    newer: bool = False


def check_produced_ref(
    root: Path, file_ref: Reference, version_ref: Reference, named: str, pinned_by: str
) -> RefOutcome:
    """Is a produced version's file still archived as ``file_ref`` and ``version_ref`` pin it?

    Args:
        root: The archive root.
        file_ref: The ``model-file`` reference,
            ``@NAMESPACE/NAME/v<N>/PATH``.
        version_ref: Its version's ``produced`` reference, pinned by
            the recipe SHA-256.
        named: How problems and notes name the reference
            (``input <target>``, ``primary file <target>``).
        pinned_by: What pins it, as a message names it ("the recipe",
            "the pairing").

    Returns:
        The problems and notes, each prefixed with ``named``; both
        empty when the reference is intact.
    """
    outcome = RefOutcome()
    findings = Findings()
    try:
        found = check_produced_input(root, file_ref.target, file_ref.target, findings)
    except InputVersionNewerError as exc:
        # Nothing here can judge it; each caller decides what an unchecked input means.
        detail = newer_detail(exc, file_ref.target)
        outcome.newer = True
        outcome.notes.append(f"{named} not checked: its version needs a newer reader ({detail})")
        return outcome
    outcome.problems += [f"{named}: {problem.detail}" for problem in findings.problems]
    if found is None:
        return outcome
    version_sha256 = found.version.pin if found.version is not None else None
    outcome.problems += [
        f"{named}: {detail}"
        for detail in pin_problems(found.sha256, version_sha256, file_ref, version_ref, pinned_by)
    ]
    return outcome


def newer_detail(exc: InputVersionNewerError, target: str) -> str:
    """Why a version needs a newer reader, without the target prefix or the remedy."""
    return str(exc).removeprefix(f"{target}: ").removesuffix(_UPGRADE)


def pin_problems(
    file_sha256: str,
    version_sha256: str | None,
    file_ref: Reference,
    version_ref: Reference,
    pinned_by: str,
) -> list[str]:
    """Where the archived file and version differ from what the references pin, unprefixed.

    Args:
        file_sha256: The SHA-256 the version's record holds for the file.
        version_sha256: The version's recipe SHA-256 its record holds.
        file_ref: The ``model-file`` reference.
        version_ref: The ``produced`` reference.
        pinned_by: What pins them, as a message names it.

    Returns:
        One text per mismatched pin; empty when both match.
    """
    problems: list[str] = []
    if file_sha256 != file_ref.pin.lower():
        problems.append(f"the record holds SHA-256 {file_sha256}, {pinned_by} pins {file_ref.pin}")
    if version_sha256 is not None and version_sha256 != version_ref.pin.lower():
        problems.append(
            f"its version's recipe SHA-256 is {version_sha256}, {pinned_by} pins {version_ref.pin}"
        )
    return problems
