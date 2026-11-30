"""The real Hugging Face client — the only module calling the library.

Isolating every client call behind this module localizes upstream API
churn to one seam (spec 0003, client-churn posture).

Auth is ambient: ``huggingface_hub`` discovers ``HF_TOKEN`` or the
``hf auth login`` token file on its own. This module passes no token
arguments, stores nothing, and never reads or logs the token value.

API facts (``model_info`` fields, ``hf_hub_download`` local-dir
behavior) were first verified against ``huggingface_hub`` 1.23.0.
They were requalified on 2026-09-21 against the supported 1.26.0
floor and then-locked 1.32.0 client, and on
2026-10-08 against the locked 1.33.0 client using the official Apache-2.0 docs at
https://huggingface.co/docs/huggingface_hub/package_reference/hf_api
and https://huggingface.co/docs/huggingface_hub/guides/download.
Discovery listing facts were requalified in the same matrix; full
provenance is pinned in spec 0022. ``model_info(..., revision=...)``
(the request path quotes the revision with ``safe=''``, so branch names
containing ``/`` pass verbatim) was verified on 2026-10-20 against the
same v1.33.0 reference and installed source; provenance in spec 0024.
"""

import logging
import time
from collections.abc import Callable, Iterator
from pathlib import Path

from huggingface_hub import HfApi, hf_hub_download, try_to_load_from_cache
from huggingface_hub.hf_api import ExpandModelProperty_T

from llm_preserver.hub.errors import MAPPED_EXCEPTIONS, PullHubError, map_hub_exception
from llm_preserver.hub.http_path import chunk_size_for, run_capped
from llm_preserver.hub.progress_bridge import transfer_tqdm_class
from llm_preserver.hub.resolved_commit import require_resolved_commit
from llm_preserver.hub.throttled_bar import download_bar_class, make_throttle
from llm_preserver.hub.types import RepoFile, RepoInfo, TransferSink
from llm_preserver.hub_discovery import HubPager, ModelSummary, RelationType, summarize
from llm_preserver.rate import MaxRate

logger = logging.getLogger(__name__)

# Discovery listing fields (spec 0006, live-verified 2026-07-13).
_DISCOVERY_EXPAND: list[ExpandModelProperty_T] = [
    "downloads",
    "lastModified",
    "gated",
    "baseModels",
]


def _first_str(value: object) -> str | None:
    """Normalize a card-data field that may be a string or list of strings."""
    if isinstance(value, str):
        return value
    if isinstance(value, list) and value and isinstance(value[0], str):
        return value[0]
    return None


class HubClient:
    """Hugging Face implementation of the hub seam.

    Downloads go through the official client (CDN redirects, retries,
    Xet backend, native within-call resume). Auth is ambient — no
    token arguments anywhere.
    """

    def __init__(
        self,
        max_rate: MaxRate | None = None,
        *,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        """Create the client.

        Args:
            max_rate: The ``--max-rate`` cap (spec 0028), spanning every
                download this client makes; None changes nothing.
            clock: Monotonic clock for the cap (test seam).
            sleep: Pause for the cap (test seam).
        """
        self._api = HfApi()
        self._throttle = make_throttle(max_rate, clock=clock, sleep=sleep)
        self._chunk_size = chunk_size_for(max_rate.bytes_per_second) if max_rate is not None else 0

    def repo_info(self, repo_id: str, revision: str | None = None) -> RepoInfo:
        """Fetch repo metadata in one ``model_info`` call.

        ``files_metadata=True`` supplies file sizes for selection and
        hub-declared LFS SHA256s for ``verified`` provenance. With a
        ``revision`` (spec 0024) the inventory is read at that branch,
        tag, or commit, and the returned ``commit`` is the full SHA it
        resolved to — the only form that reaches downloads and records.

        Args:
            repo_id: Exact hub repo id (``namespace/repo``).
            revision: Branch, tag, or commit to read; None reads the
                default branch with exactly the pre-0024 call.

        Returns:
            The repo's files and record-relevant facts.

        Raises:
            PullError: The fault-domain mapping of any client failure;
                ``PullHubError`` when a revision request comes back
                without a usable full commit.
        """
        try:
            if revision is None:
                info = self._api.model_info(repo_id, files_metadata=True)
            else:
                info = self._api.model_info(repo_id, revision=revision, files_metadata=True)
        except MAPPED_EXCEPTIONS as exc:
            raise map_hub_exception(exc) from exc
        if info.sha is None:
            raise PullHubError(f"hub returned no commit hash for {repo_id}: retry later")
        if revision is not None:
            require_resolved_commit(repo_id, revision, info.sha)
        card = info.card_data
        return RepoInfo(
            commit=info.sha,
            files=[
                RepoFile(
                    path=sibling.rfilename,
                    size=sibling.size,
                    sha256=sibling.lfs.sha256 if sibling.lfs is not None else None,
                )
                for sibling in info.siblings or []
            ],
            base_model=_first_str(card.base_model) if card is not None else None,
            pipeline_tag=info.pipeline_tag,
            license=_first_str(card.license) if card is not None else None,
        )

    def download(
        self,
        repo_id: str,
        filename: str,
        revision: str,
        dest_dir: Path,
        progress: TransferSink | None = None,
    ) -> Path:
        """Download one file at a pinned revision into a staging dir.

        Uses the client's ``local_dir`` mode, which leaves
        ``.cache/huggingface/`` bookkeeping in ``dest_dir``; the caller
        stages, hashes, and moves files, then discards the bookkeeping
        (it must never reach the archive).

        Args:
            repo_id: Exact hub repo id (``namespace/repo``).
            filename: Repo-relative file to fetch.
            revision: The pinned commit hash (never a branch name).
            dest_dir: Staging directory to download into.
            progress: Receives network bytes as they arrive (spec 0026).
                None makes exactly the pre-0026 client call, so a pull
                without ``--progress`` is unchanged.

        Returns:
            The path of the downloaded file inside ``dest_dir``.

        Raises:
            PullError: The fault-domain mapping of any client failure;
                ``PullUserError`` for a capped file over the HTTP limit.
        """
        if self._throttle is not None:
            return self._download_capped(repo_id, filename, revision, dest_dir, progress)
        try:
            if progress is None:
                local = hf_hub_download(
                    repo_id=repo_id,
                    filename=filename,
                    revision=revision,
                    local_dir=dest_dir,
                )
            else:
                local = hf_hub_download(
                    repo_id=repo_id,
                    filename=filename,
                    revision=revision,
                    local_dir=dest_dir,
                    tqdm_class=transfer_tqdm_class(progress),
                )
        except MAPPED_EXCEPTIONS as exc:
            raise map_hub_exception(exc) from exc
        return Path(local)

    def _download_capped(
        self,
        repo_id: str,
        filename: str,
        revision: str,
        dest_dir: Path,
        progress: TransferSink | None,
    ) -> Path:
        bar = download_bar_class(progress, self._throttle)
        try:
            local = run_capped(
                lambda: hf_hub_download(
                    repo_id=repo_id,
                    filename=filename,
                    revision=revision,
                    local_dir=dest_dir,
                    tqdm_class=bar,
                ),
                filename,
                self._chunk_size,
            )
        except MAPPED_EXCEPTIONS as exc:
            raise map_hub_exception(exc) from exc
        return Path(local)

    def cached_locally(self, repo_id: str, filename: str, revision: str) -> bool:
        """Whether the local Hugging Face cache holds this file at this commit.

        Mirrors the lookup ``hf_hub_download`` itself makes in local-dir
        mode before it copies a cached file into staging, which moves no
        network bytes and so reports no progress (spec 0026 criterion 3).
        Provenance — huggingface_hub v1.33.0, Apache-2.0, retrieved
        2026-11-06 from
        https://raw.githubusercontent.com/huggingface/huggingface_hub/v1.33.0/src/huggingface_hub/file_download.py:
        ``_hf_hub_download_to_local_dir`` returns an up-to-date local
        file first, then calls ``try_to_load_from_cache(repo_id=...,
        filename=..., cache_dir=..., revision=commit_hash, ...)`` and
        copies when it returns a ``str`` path; it returns ``None`` when
        the file was not cached and a sentinel when its absence was
        recorded.

        This only feeds progress reporting, so a lookup that fails for
        any reason answers False rather than failing the pull.

        Args:
            repo_id: Exact hub repo id.
            filename: Repo-relative file.
            revision: The pinned commit hash.

        Returns:
            True only when the lookup returned a cached file path.
        """
        try:
            found = try_to_load_from_cache(repo_id=repo_id, filename=filename, revision=revision)
        except Exception:
            logger.debug("local cache lookup failed for %s", filename, exc_info=True)
            return False
        return isinstance(found, str)

    def _summaries(
        self, source: Iterator[object], relation: RelationType | None = None
    ) -> Iterator[ModelSummary]:
        """Yield normalized summaries, mapping lazy-iteration failures.

        ``list_models`` is a cursor iterator — HTTP fires during
        iteration, so the fault-domain mapping must wrap the loop,
        not just the call.
        """
        try:
            for model in source:
                yield summarize(model, relation)
        except MAPPED_EXCEPTIONS as exc:
            raise map_hub_exception(exc) from exc

    def search_models(self, query: str) -> HubPager:
        """Free-text hub search — the hub's relevance order, verbatim.

        No ``sort`` is requested: re-ordering is the hub's judgment or
        nobody's (spec 0006 no-ranking invariant).
        """
        source = self._api.list_models(search=query, expand=_DISCOVERY_EXPAND)
        return HubPager(self._summaries(source))

    def list_children(self, repo_id: str, relation: RelationType) -> HubPager:
        """One relation's model-tree children, hub-sorted by downloads.

        Ordering by a stated hub fact keeps the listing useful for
        popular bases (hundreds of children) without the tool ranking.
        """
        source = self._api.list_models(
            filter=f"base_model:{relation}:{repo_id}",
            sort="downloads",
            expand=_DISCOVERY_EXPAND,
        )
        return HubPager(self._summaries(source, relation))

    def model_summary(self, repo_id: str) -> ModelSummary:
        """Light single-repo facts for parent-chain hops.

        A renamed repo comes back under its post-rename id (the hub
        redirects); the caller compares against what it asked for.

        Raises:
            PullError: The fault-domain mapping of any client failure
                (a 404 is the user-input domain).
        """
        try:
            info = self._api.model_info(repo_id, expand=_DISCOVERY_EXPAND)
        except MAPPED_EXCEPTIONS as exc:
            raise map_hub_exception(exc) from exc
        return summarize(info)
