"""``admit`` checks, collected all at once (spec 0036 criteria 1, 2, 4, 5, 10, 11).

Every check collects :class:`~llm_preserver.pairings.problems.Problem`\\ s
into one :class:`~llm_preserver.pairings.problems.Findings` instead of
raising on the first, so one refused run lists every problem, each
naming its flag, with nothing written (the ``pair add`` contract).
:class:`AdmitRefusedError` carries them and exits 5 when any problem is
5, else 2. The archived inputs are checked in :mod:`.input_checks`.
"""

import stat
from dataclasses import dataclass
from pathlib import Path
from typing import cast, get_args

from pydantic import ValidationError

from llm_preserver.envelope import redact_userinfo
from llm_preserver.pairings.checks import MAX_LAUNCH_FILE_BYTES, read_launch
from llm_preserver.pairings.commits import CheckedCommit, check_commits
from llm_preserver.pairings.problems import Findings, PairingRefusedError
from llm_preserver.records import ArtifactFormat, FileEntry
from llm_preserver.reserved_names import RESERVED_PATH_DETAIL, is_windows_reserved
from llm_preserver.sources.models import SourcesFile
from llm_preserver.sources.urls import UrlPolicy

from .ids import ProducedId, archived_case_variant

MAX_COMMAND_BYTES = MAX_LAUNCH_FILE_BYTES
"""A command longer than 1 MiB is refused (criterion 5)."""

FORMATS: tuple[str, ...] = get_args(ArtifactFormat)
"""The format directories an output may land in: those the record schema knows."""


class AdmitRefusedError(PairingRefusedError):
    """``admit`` refused the request; nothing was written."""

    subject = "the admission"


@dataclass(frozen=True)
class CheckedOutput:
    """An ``--output`` that passed every check.

    Attributes:
        local: The file the owner's tool wrote (never moved or changed).
        path: Its path inside the version, ``<fmt>/<file>``.
        format: The format directory, the first segment of ``path``.
        size: Its size in bytes when checked.
    """

    local: Path
    path: str
    format: ArtifactFormat
    size: int


def check_id(root: Path, text: str, findings: Findings) -> ProducedId | None:
    """Parse the produced id and check it against the archived spellings.

    A malformed id is an exit-2 problem naming the rule; so is one that
    differs from an archived ``@`` id (or namespace) only by case,
    naming the archived spelling (criterion 2).
    """
    try:
        produced_id = ProducedId.parse(text)
    except ValueError as exc:
        findings.add(2, text, str(exc))
        return None
    if is_windows_reserved(produced_id.name):
        findings.add(2, text, f"its NAME {RESERVED_PATH_DETAIL}")
        return None
    variant = archived_case_variant(root, produced_id)
    if variant is not None:
        findings.add(
            2,
            text,
            f"differs only by case from the archived {variant}; archives are copied to "
            "case-insensitive shares, so use the archived spelling",
        )
        return None
    return produced_id


def check_outputs(texts: list[str], findings: Findings) -> list[CheckedOutput]:
    """Check every ``--output LOCAL:ARCHIVED`` (split at the last ``:``)."""
    if not texts:
        findings.add(2, "--output", "at least one --output LOCAL:ARCHIVED is required")
        return []
    checked: list[CheckedOutput] = []
    taken = _TakenPaths()
    for text in texts:
        name = f"--output {text}"
        local_text, sep, archived = text.rpartition(":")
        if not sep or not local_text:
            findings.add(2, name, "--output takes LOCAL:ARCHIVED (split at the last ':')")
            continue
        problem = _archived_problem(archived) or taken.collision(archived)
        if problem is not None:
            findings.add(2, name, problem)
            continue
        taken.add(archived)
        size = _local_size(Path(local_text), name, findings)
        if size is not None:
            fmt = cast(ArtifactFormat, archived.split("/", 1)[0])  # checked against FORMATS
            checked.append(CheckedOutput(Path(local_text), archived, fmt, size))
    return checked


class _TakenPaths:
    """The archived paths accepted so far, casefolded, with every directory above them.

    An archive is copied to case-insensitive shares, so two paths that
    differ only by case in any component would land on one name; and a
    path that is a directory of another would have to be a file and a
    directory at once (criterion 10).
    """

    def __init__(self) -> None:
        self.files: dict[str, str] = {}
        self.dirs: dict[str, str] = {}

    def collision(self, archived: str) -> str | None:
        """Why ``archived`` cannot sit beside the paths taken so far, or None."""
        folded = archived.casefold()
        if folded in self.files:
            return f"{archived} is named by more than one --output (case is not significant)"
        if folded in self.dirs:
            return f"{archived} is a directory of another --output's path ({self.dirs[folded]})"
        for prefix in _prefixes(archived):
            if prefix.casefold() in self.files:
                return f"{archived} would sit below another --output's file {prefix}"
            spelled = self.dirs.get(prefix.casefold())
            if spelled is not None and spelled != prefix:
                return (
                    f"{prefix} differs only by case from {spelled}, a directory of another "
                    "--output's path; archives are copied to case-insensitive shares"
                )
        return None

    def add(self, archived: str) -> None:
        """Take ``archived`` and every directory above it."""
        self.files[archived.casefold()] = archived
        for prefix in _prefixes(archived):
            self.dirs.setdefault(prefix.casefold(), prefix)


def _prefixes(archived: str) -> list[str]:
    """Every directory above ``archived`` (``a/b/c`` -> ``a``, ``a/b``)."""
    parts = archived.split("/")
    return ["/".join(parts[:end]) for end in range(1, len(parts))]


def _archived_problem(archived: str) -> str | None:
    """Why ``archived`` cannot be a path inside a version, or None."""
    try:
        FileEntry(path=archived, source="original")
    except ValidationError:
        return "the archived path must be a relative path with no '..' or control characters"
    parts = archived.split("/")
    if len(parts) < 2 or any(part in {"", "."} for part in parts):
        return f"the archived path must be <format>/<file>, the format one of {', '.join(FORMATS)}"
    if parts[0] not in FORMATS:
        return f"{parts[0]} is not a known format directory; use one of {', '.join(FORMATS)}"
    reserved = [part for part in parts if is_windows_reserved(part)]
    if reserved:
        return f"the archived path's segment {reserved[0]} {RESERVED_PATH_DETAIL}"
    return None


def _local_size(local: Path, name: str, findings: Findings) -> int | None:
    """``local``'s size when it is a regular file (a symlink is refused)."""
    try:
        info = local.lstat()
    except OSError as exc:
        findings.add(2, name, f"cannot read {local}: {exc.strerror or exc}")
        return None
    if stat.S_ISLNK(info.st_mode):
        findings.add(2, name, f"{local} is a symlink; name the file itself")
        return None
    if not stat.S_ISREG(info.st_mode):
        findings.add(2, name, f"{local} is not a regular file")
        return None
    return info.st_size


def check_tool(
    root: Path,
    text: str,
    declared: SourcesFile,
    policy: UrlPolicy | None,
    findings: Findings,
) -> CheckedCommit | None:
    """Check ``--tool URL@SHA`` as ``pair add`` checks ``--engine`` / ``--commit``.

    Raises:
        SourceError: A fault of the archive itself, as
            :func:`~llm_preserver.pairings.commits.check_commits` raises.
    """
    url, sep, sha = text.rpartition("@")
    if not sep or not url or not sha:
        findings.add(
            2,
            f"--tool {redact_userinfo(text)}",
            "--tool takes URL@SHA (a declared source URL and a full commit SHA)",
        )
        return None
    slot = (f"--tool {redact_userinfo(url)} @ {sha}", url, sha)
    checked = check_commits(root, [slot], declared, policy, findings)
    return checked[0] if checked else None


def read_command(
    command: str | None, command_file: Path | None, findings: Findings
) -> tuple[str | None, list[tuple[str, str | None]]]:
    """The command to record (``--command`` or ``--command-file``), and the texts scanned.

    Exactly one is required; the text is at most 1 MiB and, from a file,
    UTF-8 minus one trailing newline.
    """
    if command is None and command_file is None:
        findings.add(2, "--command", "give --command TEXT or --command-file FILE")
        return None, []
    label = f"--command-file {command_file}" if command_file is not None else None
    text, scanned = read_launch(
        command,
        command_file,
        findings,
        flag="--command",
        file_flag="--command-file",
        file_label=label,
    )
    if command is not None and len(command.encode("utf-8")) > MAX_COMMAND_BYTES:
        findings.add(2, "--command", f"larger than {MAX_COMMAND_BYTES} bytes")
        return None, scanned
    return text, scanned
