"""Pull planning: the idempotent skip matrix.

Split out of ``pull.py`` (300-line rule): this module decides *what* a
pull must download; ``pull.py``
stages, verifies, moves, and records. Every planned download carries
its validated target path — the move phase consumes exactly what
planning checked, so no later join can re-derive (and thereby weaken)
the path.

Selective pulls relocate doc files to
``<format>/docs/<namespace>--<repo>/<filename>`` so two source repos
can never collide on ``README.md``; whole-tree snapshots keep every
file at its in-tree path (``relocate_docs=False``, spec 0004). Weights
are absolutely immutable in both shapes; ``--refresh-docs`` is the
explicit choice for replacing changed upstream docs and never applies
to weight paths (spec 0003, review adjudications 2026-07-10).
"""

import logging
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

from llm_preserver.hashing import sha256_of
from llm_preserver.hub import (
    PullEnvError,
    PullIntegrityError,
    PullUserError,
    RepoFile,
)
from llm_preserver.pull_replace import immutability_stop, is_replaceable, matches_replace
from llm_preserver.records import FileEntry, ModelRecord
from llm_preserver.replace_resolve import resolve_replacement
from llm_preserver.selection import checked_target_path

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class PlannedDownload:
    """One file the pull must fetch, with its validated destination.

    Attributes:
        repo_file: The hub file (path/size/hash) to download.
        target_rel: The model-dir-relative destination, already
            path-safety checked.
        superseded: For a replacement (``--replace`` / ``--refresh-docs``,
            spec 0027), the entry recording the archived copy the move
            phase renames aside to its dated name first. None for every
            other download. Never set for weights.
    """

    repo_file: RepoFile
    target_rel: str
    superseded: FileEntry | None = None


@dataclass(frozen=True)
class PullPlan:
    """What a pull must do: downloads to perform, on-disk files adopted.

    Attributes:
        to_download: Files to fetch, in selection order.
        adopted: Entries for unrecorded on-disk files whose hash
            matched the hub (reconcile-by-hash) — recorded, never
            re-downloaded.
        recovered: Entries recovered from a crashed replacement (spec
            0027): a dated copy left unrecorded, or new bytes already in
            place. Kept out of ``adopted`` so the progress meter's
            reused-bytes credit is not inflated.
    """

    to_download: list[PlannedDownload]
    adopted: list[FileEntry]
    recovered: list[FileEntry] = field(default_factory=list)


def _reconcile_unrecorded_file(
    planned: PlannedDownload, target_abs: Path, commit: str, model_dir: Path
) -> FileEntry:
    """Adopt an on-disk-but-unrecorded file whose hash matches the hub.

    A crash between move and record-write leaves exactly this state;
    hashing proves the bytes are the hub's, so the file is recorded
    (verified, pinned to this pull's commit) instead of refused.

    Raises:
        PullIntegrityError: If the hub publishes no hash or the on-disk
            hash differs — refuse rather than overwrite.
        PullEnvError: If the on-disk file cannot be read.
    """
    declared = planned.repo_file.sha256
    try:
        on_disk_hash = sha256_of(target_abs) if declared is not None else None
    except OSError as exc:
        raise PullEnvError(
            f"cannot read {target_abs} to reconcile it against the hub: {exc}"
        ) from exc
    if declared is None or on_disk_hash != declared.lower():
        raise PullIntegrityError(
            f"{planned.target_rel} (in {model_dir}) exists on disk but is not in the "
            "record and cannot be "
            f"reconciled against the hub (hub-declared hash: {declared or 'none published'}); "
            "the archive is payload-immutable — refusing to overwrite an unrecorded file"
        )
    logger.info("adopted unrecorded on-disk file %s (hash matches the hub)", planned.target_rel)
    return FileEntry(
        path=planned.target_rel,
        sha256=declared.lower(),
        size=target_abs.stat().st_size,
        source="original",
        provenance="verified",
        revision=commit,
    )


def plan_downloads(
    selected: Sequence[RepoFile],
    subdir: str,
    model_dir: Path,
    record: ModelRecord | None,
    *,
    repo_id: str,
    commit: str,
    refresh_docs: bool = False,
    replace: Sequence[str] = (),
    relocate_docs: bool = True,
) -> PullPlan:
    """Classify each selected file: skip, download, adopt, or hard stop.

    The idempotency matrix (spec 0003): a hub-declared hash matching a
    recorded artifact skips ("already archived"); hash-less files fall
    back to a name + size match; changed content is a hard stop —
    unless the file is a doc and ``refresh_docs`` is set, in which case
    it is re-downloaded as a replacement (weights never refresh); a
    recorded file missing on disk is archive drift — warn and
    re-download; an unrecorded on-disk file is adopted when its hash
    matches the hub, refused otherwise. Skips require the record match
    *and* the file present on disk.

    Args:
        selected: The files the selection picked.
        subdir: The format subdirectory the pull lands in.
        model_dir: The target model directory.
        record: The model's existing record, if any.
        repo_id: The source repo — names the per-source doc directory.
        commit: The pull's resolved commit, pinned on adopted files.
        refresh_docs: Allow replacing changed *doc* files, never weights.
        replace: ``--replace`` patterns (hub paths): allow replacing the
            matching changed non-weight files (spec 0027).
        relocate_docs: Route docs to the per-source docs directory
            (selective default); False keeps the tree verbatim
            (whole-tree snapshots, spec 0004).

    Returns:
        The plan: downloads to perform and on-disk files adopted.

    Raises:
        PullIntegrityError: On any refused content conflict — the
            archive is payload-immutable, never silently overwritten.
        PullUserError: If the repo supplies an unsafe filename.
        PullEnvError: If an on-disk file cannot be read for adoption.
    """
    recorded: dict[str, FileEntry] = {}
    if record is not None:
        for artifact in record.artifacts:
            for file_entry in artifact.files:
                recorded[file_entry.path] = file_entry
    targets = [
        (repo_file, checked_target_path(subdir, repo_id, repo_file.path, relocate_docs))
        for repo_file in selected
    ]
    # Names a dated copy must never take; grows as replacements choose names.
    reserved = set(recorded) | {target_rel for _, target_rel in targets}
    to_download: list[PlannedDownload] = []
    adopted: list[FileEntry] = []
    recovered: list[FileEntry] = []
    for repo_file, target_rel in targets:
        planned = PlannedDownload(repo_file=repo_file, target_rel=target_rel)
        target_abs = model_dir / target_rel
        entry = recorded.get(target_rel)
        if entry is None:
            if target_abs.exists():
                adopted.append(_reconcile_unrecorded_file(planned, target_abs, commit, model_dir))
            else:
                to_download.append(planned)
            continue
        if entry.is_superseded:
            raise PullUserError(
                f"repo file {repo_file.path!r} targets {target_rel} (in {model_dir}), which "
                "the record holds as a superseded copy; refusing to pull over it"
            )
        if repo_file.sha256 is not None and entry.sha256 is not None:
            conflict = (
                None
                if entry.sha256.lower() == repo_file.sha256.lower()
                else f"changed upstream: archived sha256 {entry.sha256} differs from "
                f"hub-declared sha256 {repo_file.sha256}"
            )
        elif entry.size == repo_file.size:
            conflict = None  # best effort without a hub hash: name + size match
        else:
            conflict = (
                f"is recorded with size {entry.size} but the hub reports size "
                f"{repo_file.size} and publishes no hash to compare"
            )
        if conflict is not None:
            if not is_replaceable(repo_file.path, refresh_docs=refresh_docs, replace=replace):
                raise immutability_stop(target_rel, conflict, repo_file.path, model_dir, replace)
            resolved = resolve_replacement(
                repo_file,
                target_rel,
                entry,
                model_dir,
                commit=commit,
                reserved=reserved,
                via="--replace" if matches_replace(repo_file.path, replace) else "--refresh-docs",
            )
            recovered.extend(resolved.recovered)
            if resolved.download:
                to_download.append(
                    PlannedDownload(repo_file, target_rel, superseded=resolved.superseded)
                )
            continue
        if target_abs.is_file():
            logger.info(
                "already archived: %s (%s)",
                target_rel,
                "hub hash matches the record"
                if repo_file.sha256 is not None and entry.sha256 is not None
                else "name and size match; hub publishes no hash",
            )
            continue
        # Recorded and content-matched, but the file is gone: the
        # archive was damaged outside the tool. Re-download rather than
        # trust the stale record; full drift detection is verify's job.
        logger.warning(
            "recorded file %s is missing on disk (archive drift); re-downloading", target_rel
        )
        to_download.append(planned)
    return PullPlan(to_download=to_download, adopted=adopted, recovered=recovered)
