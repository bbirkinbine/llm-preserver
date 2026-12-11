"""Checked before stored, all at once (spec 0033 criteria 2-6).

Every check here collects :class:`Problem`\\ s instead of raising on
the first one, so a single refused run lists everything wrong with the
request. An input problem is code 2; an archived file whose on-disk
state disagrees with its record is code 5. :class:`PairingRefusedError`
carries them all and exits 5 when any problem is 5, else 2.

Faults of the archive as a whole (marker, unreadable ``sources.json``,
git missing, an altered bare repo) are not collected: they raise at
once with their own exit codes, as ``sources pin`` does.
"""

import stat
from pathlib import Path

from llm_preserver.envelope import redact_userinfo

from .commits import CheckedCommit, check_commits
from .inputs import RecordBook, ResolvedFile, resolve_file, split_file_arg
from .problems import Findings, PairingRefusedError, Problem
from .secret_scan import scan_text

__all__ = [
    "MAX_LAUNCH_FILE_BYTES",
    "CheckedCommit",
    "Findings",
    "PairingRefusedError",
    "Problem",
    "check_commits",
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
    if book.get(model_id) is None:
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
        try:
            found = resolve_file(text, path, role, model_id, book)
        except ValueError as exc:
            findings.add(2, redact_userinfo(text), str(exc))
            continue
        if found.target in targets:  # the same file through OWNER/REPO/PATH
            findings.add(2, text, f"{found.target} is named by more than one --file")
            continue
        targets.add(found.target)
        resolved.append(found)
        check_on_disk(found, findings)
    _check_primary(roles, resolved, model_id, findings)
    return resolved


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

    A record entry with no SHA-256 is an input problem (code 2); a file
    that is missing, cannot be stat'ed, is not a regular file, or has a
    size other than the recorded one is code 5. The bytes are not
    re-hashed; ``verify`` does that.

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
    path = found.model_dir / found.path
    try:
        info = path.lstat()
    except FileNotFoundError:
        findings.add(5, found.text, f"the record lists it but {path} is missing")
        return
    except OSError as exc:
        findings.add(5, found.text, f"cannot stat {path}: {exc.strerror or exc}")
        return
    if not stat.S_ISREG(info.st_mode):
        findings.add(5, found.text, f"{path} is not a regular file")
    elif found.entry.size is not None and info.st_size != found.entry.size:
        findings.add(
            5,
            found.text,
            f"{path} is {info.st_size} bytes but its record says {found.entry.size}",
        )


def read_launch(
    launch: str | None, launch_file: Path | None, findings: Findings
) -> tuple[str | None, list[tuple[str, str | None]]]:
    """The launch line to record, and every launch text to scan for secrets.

    The launch line is ``--launch`` verbatim, or ``--launch-file``'s text
    with its bytes kept verbatim except one trailing newline. Given
    both, the run is refused, but both texts are still scanned so a
    secret in either is reported in the same run.

    Returns:
        ``(launch line, [(input name, text), ...])``; the launch line is
        None when none was given or it is refused.
    """
    file_text = _read_launch_file(launch_file, findings) if launch_file is not None else None
    scanned: list[tuple[str, str | None]] = [("--launch", launch)]
    if launch_file is not None:
        scanned.append((str(launch_file), file_text))
    if launch is not None and launch_file is not None:
        findings.add(2, "--launch-file", "give --launch or --launch-file, not both")
        return None, scanned
    return (file_text if launch_file is not None else launch), scanned


def _read_launch_file(launch_file: Path, findings: Findings) -> str | None:
    try:
        if launch_file.stat().st_size > MAX_LAUNCH_FILE_BYTES:
            findings.add(2, str(launch_file), f"larger than {MAX_LAUNCH_FILE_BYTES} bytes")
            return None
        text = launch_file.read_bytes().decode("utf-8")
    except OSError as exc:
        findings.add(2, str(launch_file), f"cannot read it: {exc.strerror or exc}")
        return None
    except UnicodeDecodeError:
        findings.add(2, str(launch_file), "not UTF-8 text")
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
