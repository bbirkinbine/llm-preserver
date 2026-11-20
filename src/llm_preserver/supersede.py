"""Names for copies a replacement moves aside, and finding them again.

Spec 0027 keeps the archived copy of a file that ``pull --replace`` (or
``--refresh-docs``) replaces. It moves aside in the same directory to
``<basename>.superseded-YYYY-MM-DD``, or ``.2``, ``.3``, ... when that
name is taken. The suffix goes at the end so runtime globs
(``*.jinja``, ``*.json``, ``*.gguf``) never pick the old copy up.

Planning fixes the name, so it must be deterministic and must never
collide with a recorded path, a selection target, or anything on disk.
Recorded paths and targets are compared casefolded, because the shares
an archive lives on often fold case. :func:`find_leftover_copy` is the
crash-recovery half. A run that renamed a copy aside and died before
writing the record leaves a dated file the record does not list, and
the re-run has to recognise it rather than strand it.
"""

import datetime
import os
import re
from collections.abc import Collection
from pathlib import Path, PurePosixPath

from llm_preserver.hashing import sha256_of
from llm_preserver.hub import PullUserError

SUPERSEDED_MARKER = ".superseded-"
"""Separator between the original basename and the replacement date."""

MAX_NAME_BYTES = 255
"""The per-name limit (UTF-8 bytes) on the filesystems archives live on
(APFS, ext4, SMB/NTFS shares). Checked at planning so an overlong name
is a clean user error, not an ``ENAMETOOLONG`` halfway through moves."""

_SUFFIX_RE = re.compile(r"(\d{4}-\d{2}-\d{2})(?:\.([1-9]\d*))?")


def utc_today() -> datetime.date:
    """Return today's date in UTC, the date a replacement is stamped with."""
    return datetime.datetime.now(datetime.UTC).date()


def dated_name_fits(target_rel: str) -> bool:
    """Whether the file's first dated name stays within the filename limit.

    The stop uses this to avoid offering ``--replace`` for a file whose
    old copy could never be kept (review round, 2026-11-20).

    Args:
        target_rel: Archive-relative path of the file.

    Returns:
        True when ``<basename>.superseded-YYYY-MM-DD`` fits in 255 bytes.
    """
    name = f"{PurePosixPath(target_rel).name}{SUPERSEDED_MARKER}0000-00-00"
    return len(name.encode("utf-8")) <= MAX_NAME_BYTES


def _join(parent: PurePosixPath, name: str) -> str:
    """Archive-relative POSIX path of ``name`` in ``parent``."""
    return name if parent == PurePosixPath(".") else f"{parent}/{name}"


def superseded_name(
    model_dir: Path, target_rel: str, on: datetime.date, reserved: Collection[str]
) -> str:
    """Choose the archive-relative path the old copy of ``target_rel`` moves to.

    Args:
        model_dir: The model directory the paths are relative to.
        target_rel: Archive-relative path of the file being replaced.
        on: The replacement's UTC date.
        reserved: Paths the name must not take: everything the record
            lists and every target of this pull. Compared casefolded.

    Returns:
        ``<dir>/<basename>.superseded-YYYY-MM-DD``, or the first free
        ``.N`` slot after it. Nothing is written to disk.

    Raises:
        PullUserError: If the chosen name exceeds 255 UTF-8 bytes.
    """
    target = PurePosixPath(target_rel)
    taken = {path.casefold() for path in reserved}
    base = f"{target.name}{SUPERSEDED_MARKER}{on.isoformat()}"
    slot = 1
    while True:
        name = base if slot == 1 else f"{base}.{slot}"
        if len(name.encode("utf-8")) > MAX_NAME_BYTES:
            # Same advice as the stop's overlong-name branch, so a flagged
            # run and a flagless one never disagree (review, 2026-11-20).
            raise PullUserError(
                f"cannot keep the archived copy of {target_rel}: its dated name {name!r} "
                f"would exceed the {MAX_NAME_BYTES}-byte filename limit, so no flag can "
                "replace it; replacing it means removing the archived copy with "
                "remove --include, then pulling again"
            )
        candidate = _join(target.parent, name)
        if candidate.casefold() not in taken and not os.path.lexists(model_dir / candidate):
            return candidate
        slot += 1


def _is_dated_copy_name(name: str, basename: str) -> bool:
    """Whether ``name`` is ``basename`` plus a well-formed dated suffix."""
    prefix = f"{basename}{SUPERSEDED_MARKER}"
    if not name.startswith(prefix):
        return False
    match = _SUFFIX_RE.fullmatch(name.removeprefix(prefix))
    if match is None:
        return False
    try:
        datetime.date.fromisoformat(match.group(1))
    except ValueError:
        return False
    return True


def copy_date(name: str) -> datetime.date:
    """Return the replacement date encoded in a dated copy's basename.

    Args:
        name: A basename :func:`superseded_name` produced.

    Raises:
        ValueError: If ``name`` carries no well-formed dated suffix.
    """
    _, marker, suffix = name.rpartition(SUPERSEDED_MARKER)
    match = _SUFFIX_RE.fullmatch(suffix) if marker else None
    if match is None:
        raise ValueError(f"{name!r} is not a dated superseded copy")
    return datetime.date.fromisoformat(match.group(1))


def find_leftover_copy(
    model_dir: Path,
    target_rel: str,
    recorded: Collection[str],
    size: int | None,
    sha256: str | None,
) -> str | None:
    """Find a dated copy of ``target_rel`` that a crashed run left unrecorded.

    Args:
        model_dir: The model directory the paths are relative to.
        target_rel: Archive-relative path of the file that was being replaced.
        recorded: Every path the record lists (compared casefolded).
        size: The old copy's recorded size; None never matches.
        sha256: The old copy's recorded hash, checked when given.

    Returns:
        The first matching archive-relative path in sorted order, or
        None. Symlinks and directories never match.
    """
    if size is None:
        return None
    target = PurePosixPath(target_rel)
    directory = model_dir / target.parent
    known = {path.casefold() for path in recorded}
    try:
        names = sorted(entry.name for entry in directory.iterdir())
    except OSError:
        return None
    for name in names:
        if not _is_dated_copy_name(name, target.name):
            continue
        candidate = _join(target.parent, name)
        path = model_dir / candidate
        if candidate.casefold() in known or path.is_symlink() or not path.is_file():
            continue
        if path.stat().st_size != size:
            continue
        if sha256 is not None and sha256_of(path).lower() != sha256.lower():
            continue
        return candidate
    return None
