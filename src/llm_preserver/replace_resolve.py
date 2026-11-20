"""Planning one replacement: what is on disk, and what to do (spec 0027).

Split out of ``pull_replace`` at the 300-line cap. A crashed replacement
can leave the target missing, or holding the new bytes, or holding an
intermediate version if upstream moved again before the re-run, while
the recorded copy sits unrecorded at a dated name. Planning classifies
what is on disk and finishes the job. It never renames new bytes aside
under the old record, and never deletes anything.
"""

import datetime
import logging
from collections.abc import Collection
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

from llm_preserver import supersede
from llm_preserver.hashing import sha256_of
from llm_preserver.hub import PullEnvError, PullIntegrityError, RepoFile
from llm_preserver.records import FileEntry

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Replacement:
    """How planning resolves one replaceable conflict.

    Attributes:
        download: Whether the new file still has to be fetched.
        superseded: The entry to record for the old copy that the move
            phase renames aside, or None when nothing is on disk to keep
            (or recovery already found it).
        recovered: Entries recovered from a crashed earlier replacement,
            recorded without moving or downloading anything.
    """

    download: bool
    superseded: FileEntry | None = None
    recovered: list[FileEntry] = field(default_factory=list)


def _as_superseded(entry: FileEntry, dated: str, target_rel: str, on: datetime.date) -> FileEntry:
    """The old entry, re-pathed to its dated copy and marked superseded."""
    data = entry.model_dump()
    data.update(path=dated, superseded_from=target_rel, superseded_on=on)
    return FileEntry.model_validate(data)


def _content_matches(
    size_on_disk: int, size: int | None, sha256: str | None, digest: str | None
) -> bool:
    """Whether on-disk bytes match a (size, hash) claim; None hash skips the hash."""
    if sha256 is not None:
        return (size is None or size == size_on_disk) and digest == sha256.lower()
    return size is not None and size == size_on_disk


def _recover_leftover(
    model_dir: Path, target_rel: str, entry: FileEntry, reserved: Collection[str]
) -> list[FileEntry]:
    """Record a dated copy a crashed replacement left unrecorded, if any.

    ``reserved`` holds every recorded path *and* every target of this
    pull: a hub file that happens to carry a dated-looking name is this
    pull's payload, never the old copy (adversarial review, 2026-11-20).
    """
    found = supersede.find_leftover_copy(model_dir, target_rel, reserved, entry.size, entry.sha256)
    if found is None:
        return []
    on = supersede.copy_date(PurePosixPath(found).name)
    logger.info(
        "will record %s as the archived copy of %s (left by an interrupted replacement)",
        found,
        target_rel,
    )
    return [_as_superseded(entry, found, target_rel, on)]


def resolve_replacement(
    repo_file: RepoFile,
    target_rel: str,
    entry: FileEntry,
    model_dir: Path,
    *,
    commit: str,
    reserved: set[str],
    via: str,
) -> Replacement:
    """Classify what is on disk at a replaceable conflict and plan it.

    Args:
        repo_file: The changed hub file.
        target_rel: Its archive-relative destination.
        entry: The record's entry for that destination (the old content).
        model_dir: The model directory.
        commit: The pull's commit, pinned on a recovered new entry.
        reserved: Every recorded path and pull target. The dated copy's
            name must avoid them, and the chosen name is added so a later
            replacement in this plan cannot take it. Recovery never claims
            one as a leftover copy.
        via: The flag that made it replaceable, for the log line.

    Returns:
        The replacement plan for this file.

    Raises:
        PullIntegrityError: If the on-disk file matches neither the
            record nor the hub and no interrupted replacement explains
            it; ``verify`` is the place to look. When one does (its
            recorded copy sits unrecorded at a dated name), the file in
            place is kept as a second dated copy instead.
        PullEnvError: If the on-disk file cannot be read.
        PullUserError: If the dated name would be too long.
    """
    target_abs = model_dir / target_rel
    if not target_abs.exists():
        recovered = _recover_leftover(model_dir, target_rel, entry, reserved)
        if not recovered:
            logger.info(
                "will replace changed file %s (%s); no archived copy on disk to keep",
                target_rel,
                via,
            )
        return Replacement(download=True, recovered=recovered)
    try:
        size_on_disk = target_abs.stat().st_size
        needs_hash = size_on_disk in (entry.size, repo_file.size) and (
            entry.sha256 is not None or repo_file.sha256 is not None
        )
        digest = sha256_of(target_abs) if needs_hash else None
    except OSError as exc:
        raise PullEnvError(f"cannot read {target_abs} to plan its replacement: {exc}") from exc
    if _content_matches(size_on_disk, entry.size, entry.sha256, digest):
        on = supersede.utc_today()
        dated = supersede.superseded_name(model_dir, target_rel, on, reserved)
        reserved.add(dated)
        logger.info(
            "will replace changed file %s (%s); archived copy kept as %s", target_rel, via, dated
        )
        return Replacement(download=True, superseded=_as_superseded(entry, dated, target_rel, on))
    if _content_matches(size_on_disk, repo_file.size, repo_file.sha256, digest):
        # A crash after the move and before the record: the new bytes are
        # already in place. Record them; never rename them aside.
        if digest is None:
            digest = sha256_of(target_abs)
        new_entry = FileEntry(
            path=target_rel,
            sha256=digest,
            size=size_on_disk,
            source="original",
            provenance="verified" if repo_file.sha256 is not None else "hashed-locally",
            revision=commit,
        )
        logger.info("will record %s: an interrupted pull already replaced it", target_rel)
        return Replacement(
            download=False,
            recovered=[new_entry, *_recover_leftover(model_dir, target_rel, entry, reserved)],
        )
    leftover = _recover_leftover(model_dir, target_rel, entry, reserved)
    if not leftover:
        # No sign of an interrupted replacement, so this may be damage;
        # never re-label unexplained bytes as a kept copy.
        raise PullIntegrityError(
            f"{target_rel} (in {model_dir}) matches neither its record nor the hub, so it "
            "cannot be replaced safely; run verify on this model to see what changed on disk"
        )
    # An interrupted replacement, and upstream moved again before this
    # re-run: the recorded bytes sit at a dated name, and the file in
    # place is an intermediate version nothing recorded. Keep it too, as
    # its own dated copy; nothing is deleted (Brian, 2026-11-20).
    try:
        intermediate_digest = digest if digest is not None else sha256_of(target_abs)
    except OSError as exc:
        raise PullEnvError(f"cannot read {target_abs} to plan its replacement: {exc}") from exc
    on = supersede.utc_today()
    dated = supersede.superseded_name(model_dir, target_rel, on, reserved)
    reserved.add(dated)
    intermediate = FileEntry(
        path=dated,
        sha256=intermediate_digest,
        size=size_on_disk,
        source="original",
        provenance="hashed-locally",
        revision=None,  # which commit it came from was never recorded
        superseded_from=target_rel,
        superseded_on=on,
    )
    logger.warning(
        "%s holds a version an interrupted pull left and nothing recorded; "
        "will keep it as %s (commit unknown) and replace it (%s)",
        target_rel,
        dated,
        via,
    )
    return Replacement(download=True, superseded=intermediate, recovered=leftover)
