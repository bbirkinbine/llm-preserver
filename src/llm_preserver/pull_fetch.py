"""Per-file fetch for a pull's transfer phase: fetch, hash, verify, retry.

Split out of ``pull_transfer`` (spec 0030 pass 0) to keep it under the
file-size cap. ``fetch_verified`` fetches one planned file into staging,
hashes it, and checks it against the hub-declared hash. A mismatch on
the client's default path is retried once over plain HTTP (spec 0030,
issue #85: a CIFS-backed pull got a different wrong hash from Xet on
each attempt, and the same shard over plain HTTP was correct). The hash
gate itself is unchanged and always has the last word: a file that
fails it never enters the archive. ``pull_transfer`` owns the loop and
the move into the archive.
"""

import logging
from dataclasses import dataclass
from pathlib import Path

from llm_preserver.hashing import sha256_of
from llm_preserver.hub import (
    HubClientProtocol,
    PullHttpLimitError,
    PullIntegrityError,
    RepoInfo,
)
from llm_preserver.hub.http_path import exceeds_http_limit
from llm_preserver.hub.types import RequestedTransport
from llm_preserver.pull_plan import PlannedDownload
from llm_preserver.pull_progress import PullProgress
from llm_preserver.records import Transport
from llm_preserver.render import clean_text

logger = logging.getLogger(__name__)

_TRANSPORT_LABEL = {"client-default": "client default", "http": "plain HTTP"}
"""The ``downloading n of m`` suffix for each requested transport."""


def _first_source(*, already_staged: bool, cached_locally: bool) -> str:
    """What supplied the first attempt's bytes, as far as the tool observed.

    Staging wins over the cache, as in the client and the meter: a local
    file whose bookkeeping matches is reused before the cache is tried.
    Only bytes neither held are said to come "over the client's default
    path"; mismatch messages are what an issue #85 investigation reads.
    """
    if already_staged:
        return "the copy staging already held at its declared size"
    if cached_locally:
        return "the copy in the local Hugging Face cache"
    return "the client's default path"


def discard_corrupt_staged_file(staging_dir: Path, local: Path, hub_path: str) -> None:
    """Drop a hash-mismatched download so a retry cannot reuse it.

    The client's ``.cache/huggingface`` bookkeeping marks the staged
    file complete; left in place, every retry would reuse the corrupt
    bytes and re-fail forever.

    Args:
        staging_dir: The pull's staging directory.
        local: The staged file to delete.
        hub_path: The file's repo-relative path, which names its
            bookkeeping sidecar.
    """
    local.unlink(missing_ok=True)
    metadata = staging_dir / ".cache" / "huggingface" / "download" / f"{hub_path}.metadata"
    metadata.unlink(missing_ok=True)


def staged_at_declared_size(staging_dir: Path, planned: PlannedDownload) -> bool:
    """Whether staging already holds this file at its hub-declared size.

    The same per-file rule as ``pull_preflight.already_staged_bytes``: a
    size-less file never counts, since nothing says it is complete.

    Args:
        staging_dir: The pull's staging directory.
        planned: The planned download to look for.

    Returns:
        True only when the staged file exists at the declared size.
    """
    expected = planned.repo_file.size
    if expected is None:
        return False
    staged = staging_dir / planned.repo_file.path
    try:
        return staged.is_file() and staged.stat().st_size == expected
    except OSError:
        return False


@dataclass(frozen=True)
class FetchedFile:
    """One planned file, staged and verified.

    Attributes:
        local: The staged file.
        digest: Its SHA256 hex digest.
        transport: How its bytes were requested; None when they came
            from an earlier process (staged before the call, or copied
            from the local client cache), which the record calls unknown.
    """

    local: Path
    digest: str
    transport: Transport | None


@dataclass(frozen=True)
class FetchTarget:
    """Where one planned file comes from and goes: the per-pull constants.

    Attributes:
        client: The hub seam.
        repo_id: Exact hub repo id.
        info: Repo metadata at the pinned commit.
        staging_dir: The pull's staging directory.
        progress: The ``--progress`` meter (spec 0026), or None.
        count: Number of planned downloads (the ``m`` of ``n of m``).
        requested: The transport the client asks for (spec 0030).
    """

    client: HubClientProtocol
    repo_id: str
    info: RepoInfo
    staging_dir: Path
    progress: PullProgress | None
    count: int
    requested: RequestedTransport


def downloading_line(index: int, count: int, hub_path: str, requested: RequestedTransport) -> str:
    """The per-file INFO line, naming the transport asked for (criterion 6)."""
    return f"downloading {index} of {count}: {hub_path} ({_TRANSPORT_LABEL[requested]})"


def _hash(local: Path, progress: PullProgress | None) -> str:
    if progress is None:
        return sha256_of(local)
    progress.start_hash(local.stat().st_size)
    return sha256_of(local, progress=progress.add_hash_bytes)


def _first_attempt(
    target: FetchTarget, planned: PlannedDownload, index: int, *, reused: tuple[bool, bool]
) -> Path:
    """The ordinary fetch: exactly the pre-0030 client call."""
    hub_path = planned.repo_file.path
    progress = target.progress
    if progress is None:
        return target.client.download(
            repo_id=target.repo_id,
            filename=hub_path,
            revision=target.info.commit,
            dest_dir=target.staging_dir,
        )
    already_staged, cached_locally = reused
    progress.start_file(
        index,
        hub_path,
        declared_size=planned.repo_file.size,
        already_staged=already_staged,
        cached_locally=cached_locally,
    )
    return target.client.download(
        repo_id=target.repo_id,
        filename=hub_path,
        revision=target.info.commit,
        dest_dir=target.staging_dir,
        progress=progress,
    )


def _no_fallback_error(hub_path: str, declared: str, digest: str) -> PullIntegrityError:
    return PullIntegrityError(
        f"sha256 mismatch for {clean_text(hub_path, single_line=True)} after download: "
        f"hub declared {declared}, local hash is {digest}; the file never entered the "
        "archive, and the plain-HTTP fallback is unavailable for files over the client's "
        "plain-HTTP size limit"
    )


def _retry_over_plain_http(
    target: FetchTarget, planned: PlannedDownload, index: int, first: tuple[str, str]
) -> tuple[Path, str]:
    """The spec 0030 fallback: one plain-HTTP fetch of one file, then hash it.

    ``first`` is the first attempt's source (``_first_source``) and digest.
    """
    hub_path = planned.repo_file.path
    declared = planned.repo_file.sha256 or ""
    source, first_digest = first
    logger.warning(
        "sha256 mismatch for %s from %s: hub declared %s, local hash is %s; "
        "discarded — retrying once over plain HTTP",
        clean_text(hub_path, single_line=True),
        source,
        declared,
        first_digest,
    )
    if target.progress is not None:
        target.progress.restart_file()
    logger.info("downloading %d of %d: %s (plain HTTP, retry)", index, target.count, hub_path)
    try:
        local = target.client.download_plain_http(
            repo_id=target.repo_id,
            filename=hub_path,
            revision=target.info.commit,
            dest_dir=target.staging_dir,
            progress=target.progress,
        )
    except PullHttpLimitError as exc:
        # Never let the spec 0029 carrier reach the CLI: it would print an
        # uncapped follow-up command for a pull that was never capped.
        raise _no_fallback_error(hub_path, declared, first_digest) from exc
    return local, _hash(local, target.progress)


def fetch_verified(target: FetchTarget, planned: PlannedDownload, index: int) -> FetchedFile:
    """Fetch, hash and verify one planned file, retrying once over plain HTTP.

    A file whose hash does not match the hub's is discarded with its
    client bookkeeping, so nothing can reuse it. On the client's default
    path the file is then re-fetched once over plain HTTP (criteria
    10-11); a file over the plain-HTTP limit cannot be (criterion 14),
    and bytes a plain-HTTP pull fetched itself are not retried over the
    same transport (criterion 13). Bytes reused from staging or the local
    cache are always re-fetched once, on any pull. A hub-hashless file has no mismatch to
    detect and is never retried.

    Args:
        target: The per-pull constants.
        planned: The planned download.
        index: The file's 1-based position in the pull.

    Returns:
        The staged, verified file and how its bytes were requested.

    Raises:
        PullIntegrityError: The hash gate failed and no retry was
            possible, or the retry failed it too; the file never
            entered the archive.
    """
    hub_path = planned.repo_file.path
    staging_dir = target.staging_dir
    # Probed on every pull (checkpoint answer 2): bytes from an earlier
    # process record an unknown transport.
    already_staged = staged_at_declared_size(staging_dir, planned)
    cached_locally = target.client.cached_locally(target.repo_id, hub_path, target.info.commit)
    reused = already_staged or cached_locally
    local = _first_attempt(target, planned, index, reused=(already_staged, cached_locally))
    digest = _hash(local, target.progress)
    declared = planned.repo_file.sha256
    if declared is None or digest == declared.lower():
        return _finish(target, local, digest, None if reused else target.requested)
    discard_corrupt_staged_file(staging_dir, local, hub_path)
    # Criterion 13: bytes this pull fetched over plain HTTP are not retried
    # over plain HTTP. Reused bytes are (checkpoint 2026-12-10): they never
    # crossed this pull's network, and re-running would reuse them again.
    if target.requested == "http" and not reused:
        raise PullIntegrityError(
            f"sha256 mismatch for {hub_path} after download: hub declared {declared}, "
            f"local hash is {digest}; the file never entered the archive — retry the pull"
        )
    if exceeds_http_limit(planned.repo_file.size):
        raise _no_fallback_error(hub_path, declared, digest)
    source = _first_source(already_staged=already_staged, cached_locally=cached_locally)
    local, retried = _retry_over_plain_http(target, planned, index, (source, digest))
    if retried != declared.lower():
        discard_corrupt_staged_file(staging_dir, local, hub_path)
        raise PullIntegrityError(
            f"sha256 mismatch for {clean_text(hub_path, single_line=True)} on both attempts: "
            f"hub declared {declared}, {source} gave {digest}, plain HTTP "
            f"gave {retried}; the file never entered the archive"
        )
    return _finish(target, local, retried, "http-fallback")


def _finish(
    target: FetchTarget, local: Path, digest: str, transport: Transport | None
) -> FetchedFile:
    """Close the file out in the meter, only once it has passed the gate."""
    if target.progress is not None:
        target.progress.finish_file(local.stat().st_size)
    return FetchedFile(local=local, digest=digest, transport=transport)
