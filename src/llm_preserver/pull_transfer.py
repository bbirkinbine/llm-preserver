"""The byte-moving phase of a pull: stage, hash, verify, move, lock.

Split out of ``pull`` so orchestration and transfer stay under the
file-size cap independently; the per-file fetch helpers live in
``pull_fetch``. The invariants live here: files are
hashed in staging, verified against the hub-declared hash when one
exists, and only then move into the canonical model directory; a
hash mismatch discards the staged bytes so a retry cannot reuse
them (spec 0030 retries once over plain HTTP, in ``pull_fetch``);
archived payload is locked read-only after the move. Each newly fetched
file records its transport and the client versions it ran with.
"""

import logging
from collections.abc import Sequence
from pathlib import Path

from llm_preserver.file_locks import rename_locked
from llm_preserver.hub import (
    HubClientProtocol,
    PullIntegrityError,
    PullUserError,
    RepoInfo,
)
from llm_preserver.hub.client_versions import InstalledClients, installed_clients
from llm_preserver.pull_fetch import FetchedFile, FetchTarget, downloading_line, fetch_verified
from llm_preserver.pull_plan import PlannedDownload
from llm_preserver.pull_progress import PullProgress
from llm_preserver.records import ClientVersions, FileEntry

logger = logging.getLogger(__name__)


def _move_into_archive(
    staged: Sequence[tuple[PlannedDownload, FetchedFile]],
    model_dir: Path,
    commit: str,
    clients: InstalledClients,
) -> list[FileEntry]:
    """Move fully hashed staged files into place; lock and describe them.

    Consumes the exact target paths planning validated, and re-checks
    containment right before the write — the archive must be impossible
    to escape even if an earlier check regresses. A replacement
    (``--replace`` / ``--refresh-docs``, spec 0027) first renames the
    archived copy aside to the dated name planning chose; nothing is
    ever overwritten, and weight paths never plan a replacement.

    Returns:
        Entries for the moved files, followed by the superseded entries
        for the copies renamed aside.

    Raises:
        PullIntegrityError: If something already sits at a dated name
            (it appeared after planning), or the copy to keep is gone.
    """
    entries: list[FileEntry] = []
    kept: list[FileEntry] = []
    model_root = model_dir.resolve()
    versions = ClientVersions(huggingface_hub=clients.huggingface_hub, hf_xet=clients.hf_xet)
    for planned, fetched in staged:
        local, digest = fetched.local, fetched.digest
        target = model_dir / planned.target_rel
        if not target.resolve().is_relative_to(model_root):
            raise PullUserError(
                f"repo supplies an unsafe filename {planned.repo_file.path!r}: "
                f"target escapes the model directory {model_dir}"
            )
        target.parent.mkdir(parents=True, exist_ok=True)
        if planned.superseded is not None:
            _keep_archived_copy(model_dir, model_root, target, planned.superseded.path)
            kept.append(planned.superseded)
        size = local.stat().st_size
        local.replace(target)
        # ADR 0001 payload locking: clear write permission after the move.
        target.chmod(target.stat().st_mode & ~0o222)
        entries.append(
            FileEntry(
                path=planned.target_rel,
                sha256=digest,
                size=size,
                source="original",
                # digest == hub hash was enforced before the move.
                provenance="verified" if planned.repo_file.sha256 is not None else "hashed-locally",
                revision=commit,
                # Spec 0030: unknown (None) for bytes from an earlier process.
                transport=fetched.transport,
                client_versions=None if fetched.transport is None else versions,
            )
        )
    return [*entries, *kept]


def _keep_archived_copy(model_dir: Path, model_root: Path, target: Path, dated_rel: str) -> None:
    """Rename the archived copy at ``target`` aside to ``dated_rel``.

    Raises:
        PullUserError: If the dated path escapes the model directory.
        PullIntegrityError: If the dated name is taken, or the copy to
            keep is no longer on disk.
    """
    dated = model_dir / dated_rel
    if not dated.parent.resolve().is_relative_to(model_root):
        raise PullUserError(
            f"dated copy path {dated_rel!r} escapes the model directory {model_dir}"
        )
    if not target.is_file() or target.is_symlink():
        raise PullIntegrityError(
            f"{target} vanished or changed type after planning; refusing to replace it "
            "without the archived copy to keep"
        )
    try:
        rename_locked(target, dated)
    except FileExistsError as exc:
        raise PullIntegrityError(
            f"cannot keep the archived copy of {target}: {dated} appeared after planning; "
            "refusing to overwrite it — re-run the pull to choose a free name"
        ) from exc


def download_and_archive(
    client: HubClientProtocol,
    repo_id: str,
    info: RepoInfo,
    to_download: Sequence[PlannedDownload],
    staging_dir: Path,
    model_dir: Path,
    *,
    progress: PullProgress | None = None,
) -> list[FileEntry]:
    """Stage, hash, verify, and move every planned download.

    Args:
        client: The hub seam.
        repo_id: Exact hub repo id.
        info: Repo metadata at the pinned commit.
        to_download: The planned downloads, in order.
        staging_dir: The pull's staging directory.
        model_dir: The model directory files move into.
        progress: The ``--progress`` meter (spec 0026), already begun;
            None changes nothing about the transfer.

    Returns:
        Record entries for the archived files.
    """
    staging_dir.mkdir(parents=True, exist_ok=True)
    if not to_download:
        return []
    clients = installed_clients()
    # Spec 0030 criterion 5: name the client stack once, before any bytes.
    logger.info(
        "hugging face client: huggingface_hub %s, hf_xet %s",
        clients.huggingface_hub,
        clients.hf_xet or "not installed",
    )
    target = FetchTarget(
        client=client,
        repo_id=repo_id,
        info=info,
        staging_dir=staging_dir,
        progress=progress,
        count=len(to_download),
        requested=client.requested_transport(),
    )
    staged: list[tuple[PlannedDownload, FetchedFile]] = []
    for index, planned in enumerate(to_download, start=1):
        hub_path = planned.repo_file.path
        # "n of m" on every pull (spec 0004, ratified 2026-07-11): a
        # non-TTY run still shows which shard is in flight.
        logger.info(downloading_line(index, len(to_download), hub_path, target.requested))
        logger.debug("revision %s, staging %s", info.commit, staging_dir)
        staged.append((planned, fetch_verified(target, planned, index)))
    return _move_into_archive(staged, model_dir, info.commit, clients)


def relock_recovered(model_dir: Path, entries: Sequence[FileEntry]) -> None:
    """Clear write bits on files recovered from an interrupted replacement.

    A crash between a move and its ``chmod a-w`` leaves the file writable,
    and recovery (spec 0027) records it as found. Re-locking here, before
    the record is written, keeps criterion 5's "stays locked" true. A
    file with no write bits is left alone: an immutable one rejects
    ``chmod`` outright, and it is already locked.

    Raises:
        OSError: If a writable recovered file cannot be locked.
    """
    for entry in entries:
        path = model_dir / entry.path
        if path.is_symlink():
            continue
        mode = path.stat().st_mode
        if mode & 0o222:
            path.chmod(mode & ~0o222)
