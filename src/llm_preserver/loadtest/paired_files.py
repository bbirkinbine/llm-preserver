"""``pair test``: every paired model file is still archived as pinned (spec 0035 criterion 6).

A pairing pins each model file by the SHA-256 its record held when the
pairing was made. Before a test runs, each file must still be listed in
its model's record at the same path with that same SHA-256, and be on
disk as a regular file of the recorded size (``pair add``'s
:func:`~llm_preserver.pairings.checks.check_on_disk`). A path the record
no longer lists, or one it lists with a different SHA-256 (a ``pull
--replace`` since the pairing), is a code-5 problem: the archive no
longer holds what the pairing names at that path, and ``verify`` says
more. The bytes are not re-hashed here (spec non-goal).

A file of a produced version (spec 0037 criterion 6) is checked by
:func:`~llm_preserver.verify.produced_refs.check_produced_ref`, the
check ``verify`` runs: the version is archived with a readable record,
its recipe still hashes to its record's pin, the file is in the record
and on disk at its recorded size, and both pins (the file's SHA-256 and
the version's recipe SHA-256) match the pairing. Every problem it finds,
a version that is gone included, is code 5 naming the target (decision
D3: at test time the pairing exists, so a change under it is integrity,
not bad input). A version whose record or recipe needs a newer reader
raises :class:`~llm_preserver.sources.errors.SourceArchiveError`
(exit 1, upgrade), as a pairing a newer tool wrote does.
"""

from pathlib import Path

from llm_preserver.pairings.checks import check_on_disk
from llm_preserver.pairings.inputs import RecordBook, ResolvedFile, find_file_entry
from llm_preserver.pairings.models import PairedFile, PairingFile
from llm_preserver.pairings.problems import Findings
from llm_preserver.references import Reference, split_model_file_target
from llm_preserver.sources.errors import SourceArchiveError
from llm_preserver.verify.produced_refs import check_produced_ref

CHANGED = "changed since the pairing; run `verify` for detail"
"""The remedy every code-5 paired-file problem ends with."""


def check_paired_files(root: Path, pairing: PairingFile, findings: Findings) -> None:
    """Check every file ``pairing`` lists; collect a code-5 problem per changed file.

    Args:
        root: The archive root.
        pairing: The pairing under test.
        findings: Where problems are collected; each names the file by
            its ``OWNER/REPO/PATH`` (or ``@NAMESPACE/NAME/v<N>/PATH``) target.

    Raises:
        SourceArchiveError: A paired produced version needs a newer
            reader than this tool (exit 1, upgrade).
    """
    book = RecordBook(root)
    for paired in pairing.files:
        if paired.version is not None:
            _check_produced(root, paired.ref, paired.version, findings)
        else:
            _check_one(paired, book, findings)


def _check_produced(
    root: Path, file_ref: Reference, version_ref: Reference, findings: Findings
) -> None:
    """Check a produced version's file through ``verify``'s check; every problem is code 5."""
    target = file_ref.target
    outcome = check_produced_ref(root, file_ref, version_ref, target, "the pairing")
    if outcome.newer:
        raise SourceArchiveError(f"{outcome.notes[0]}; upgrade llm-preserver to test this pairing")
    prefix = f"{target}: "  # each problem starts with ``named``; the finding's input says it
    for problem in outcome.problems:
        findings.add(5, target, f"{problem.removeprefix(prefix)}; {CHANGED}")


def _check_one(paired: PairedFile, book: RecordBook, findings: Findings) -> None:
    target, pin = paired.ref.target, paired.ref.pin.lower()
    try:
        model_id, path = split_model_file_target(target)
    except ValueError as exc:
        findings.add(2, target, f"the pairing's file reference cannot be resolved: {exc}")
        return
    record = book.get(model_id)
    if record is None:
        reason = book.errors.get(model_id, "not an archived model")
        findings.add(5, target, f"{model_id}: {reason}; {CHANGED}")
        return
    entry = find_file_entry(record, path)
    if entry is None:
        findings.add(5, target, f"the record of {model_id} no longer lists it; {CHANGED}")
        return
    held = (entry.sha256 or "").lower()
    if held != pin:
        findings.add(
            5,
            target,
            f"the record holds SHA-256 {held or 'none'}, the pairing pins {pin}; {CHANGED}",
        )
        return
    check_on_disk(
        ResolvedFile(
            text=target,
            role=paired.role,
            model_id=model_id,
            path=path,
            entry=entry,
            model_dir=book.model_dir(model_id),
            record_schema_version=record.record_schema_version,
        ),
        findings,
    )
