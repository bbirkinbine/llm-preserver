"""Checked before stored, all at once (spec 0033 criteria 2-6).

Every check here collects :class:`Problem`\\ s instead of raising on
the first one, so a single refused run lists everything wrong with the
request. An input problem is code 2; an archived file whose on-disk
state disagrees with its record is code 5. :class:`PairingRefusedError`
carries them all and exits 5 when any problem is 5, else 2.

Faults of the archive as a whole (marker, unreadable ``sources.json``,
git missing, an altered bare repo) are not collected: they raise at
once with their own exit codes, as ``sources pin`` does. So is a
produced version whose record or recipe needs a newer reader (exit 1;
spec 0037 criterion 3).

A ``--file`` within a produced ``MODEL_ID``, or one starting with
``@``, is resolved by :mod:`.produced_files`; every other one by
:func:`~.inputs.resolve_file`, as before spec 0037.
"""

from pathlib import Path

from llm_preserver.envelope import redact_userinfo

from .commits import CheckedCommit, check_commits
from .file_entries import check_entry_on_disk
from .inputs import RecordBook, ResolvedFile, resolve_file, split_file_arg
from .models import Role
from .problems import Findings, PairingRefusedError, Problem
from .produced_files import check_produced_model_id, is_produced_id, resolve_with_produced
from .secret_scan import scan_text

__all__ = [
    "MAX_LAUNCH_FILE_BYTES",
    "CheckedCommit",
    "Findings",
    "PairingRefusedError",
    "Problem",
    "check_commits",
    "check_entry_on_disk",
    "check_files",
    "check_on_disk",
    "check_secrets",
    "read_launch",
]

MAX_LAUNCH_FILE_BYTES = 1024 * 1024
"""A launch line longer than this is not a launch line."""


def check_files(
    file_args: list[str], model_id: str, book: RecordBook, findings: Findings
) -> list[ResolvedFile]:
    """Resolve every ``--file`` and check it is archived as recorded."""
    if is_produced_id(model_id):
        if not check_produced_model_id(book.root, model_id, findings):
            return []
    elif book.get(model_id) is None:
        reason = book.errors.get(model_id, "not an archived model")
        findings.add(2, model_id, f"{reason}; pair a model this archive holds")
        return []
    resolved: list[ResolvedFile] = []
    seen: set[str] = set()
    targets: set[str] = set()
    roles: list[str] = []
    for text in file_args:
        try:
            path, role = split_file_arg(text)
        except ValueError as exc:
            findings.add(2, redact_userinfo(text), str(exc))
            continue
        roles.append(role)
        if path in seen:
            findings.add(2, text, f"{path} is named by more than one --file")
            continue
        seen.add(path)
        found = _resolve(text, path, role, model_id, book, findings)
        if found is None:
            continue
        if found.target in targets:  # the same file named by its full target too
            findings.add(2, text, f"{found.target} is named by more than one --file")
            continue
        targets.add(found.target)
        resolved.append(found)
        if found.version is None:  # a produced file's checks are already done
            check_on_disk(found, findings)
    _check_primary(roles, resolved, model_id, findings)
    return resolved


def _resolve(
    text: str, path: str, role: Role, model_id: str, book: RecordBook, findings: Findings
) -> ResolvedFile | None:
    """One ``--file``, resolved; None (its problems collected) when it does not resolve."""
    if is_produced_id(model_id) or path.startswith("@"):
        return resolve_with_produced(text, path, role, model_id, book, findings)
    try:
        return resolve_file(text, path, role, model_id, book)
    except ValueError as exc:
        findings.add(2, redact_userinfo(text), str(exc))
        return None


def _check_primary(
    roles: list[str], resolved: list[ResolvedFile], model_id: str, findings: Findings
) -> None:
    count = roles.count("primary")
    if count != 1:
        findings.add(2, "--file", f"exactly one file must have role primary, found {count}")
        return
    for found in resolved:
        if found.role == "primary" and found.model_id != model_id:
            findings.add(
                2,
                found.text,
                f"the primary file must belong to {model_id}, the model the pairing is "
                f"filed under; pair it under {found.model_id} instead",
            )


def check_on_disk(found: ResolvedFile, findings: Findings) -> None:
    """Check ``found`` is on disk as its record says: a regular file of its size.

    A record entry with no SHA-256 is an input problem (code 2); the
    on-disk checks are :func:`check_entry_on_disk`'s.

    Args:
        found: The resolved file and its record entry.
        findings: Where problems are collected.
    """
    if found.entry.sha256 is None:
        findings.add(
            2,
            found.text,
            "its record holds no SHA-256, so a pairing could not pin it; "
            "pair a file the record hashes (`show MODEL_ID` lists them)",
        )
        return
    check_entry_on_disk(found.text, found.entry, found.model_dir / found.path, findings)


def read_launch(
    launch: str | None,
    launch_file: Path | None,
    findings: Findings,
    *,
    flag: str = "--launch",
    file_flag: str = "--launch-file",
    file_label: str | None = None,
) -> tuple[str | None, list[tuple[str, str | None]]]:
    """The verbatim text to record, and every text to scan for secrets.

    The text is ``flag``'s value verbatim, or ``file_flag``'s file text
    with its bytes kept verbatim except one trailing newline. Given
    both, the run is refused, but both texts are still scanned so a
    secret in either is reported in the same run. ``pair add`` reads its
    launch line here and ``admit`` its command (``--command`` /
    ``--command-file``, spec 0036 criterion 5).

    Args:
        launch: ``flag``'s value.
        launch_file: ``file_flag``'s file.
        findings: Where problems are collected.
        flag: The text flag's name, for problem reports.
        file_flag: The file flag's name, for problem reports.
        file_label: How problems and secret hits name the file; its
            path when None.

    Returns:
        ``(text, [(input name, text), ...])``; the text is None when
        none was given or it is refused.
    """
    label = file_label if file_label is not None else str(launch_file)
    file_text = _read_launch_file(launch_file, label, findings) if launch_file is not None else None
    scanned: list[tuple[str, str | None]] = [(flag, launch)]
    if launch_file is not None:
        scanned.append((label, file_text))
    if launch is not None and launch_file is not None:
        findings.add(2, file_flag, f"give {flag} or {file_flag}, not both")
        return None, scanned
    return (file_text if launch_file is not None else launch), scanned


def _read_launch_file(launch_file: Path, label: str, findings: Findings) -> str | None:
    try:
        if launch_file.stat().st_size > MAX_LAUNCH_FILE_BYTES:
            findings.add(2, label, f"larger than {MAX_LAUNCH_FILE_BYTES} bytes")
            return None
        text = launch_file.read_bytes().decode("utf-8")
    except OSError as exc:
        findings.add(2, label, f"cannot read it: {exc.strerror or exc}")
        return None
    except UnicodeDecodeError:
        findings.add(2, label, "not UTF-8 text")
        return None
    return text.removesuffix("\n")


def check_secrets(inputs: list[tuple[str, str | None]], findings: Findings, *, remedy: str) -> None:
    """Scan each ``(name, text)`` input; every hit is an exit-2 problem.

    A problem names the input and the line, never the value (criterion 5).

    Args:
        inputs: ``(input name, text)`` pairs; a None text is skipped.
        findings: Where problems are collected.
        remedy: What the human should do, appended to each problem's
            detail (``pair add`` and ``pair test`` say different things).
    """
    for name, text in inputs:
        if text is None:
            continue
        for finding in scan_text(name, text):
            findings.add(
                2, finding.input, f"line {finding.line}: looks like {finding.kind}; {remedy}"
            )
