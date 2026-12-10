"""The real Hugging Face client — the only module calling the library.

Isolating every client call behind this module localizes upstream API
churn to one seam (spec 0003, client-churn posture). The metadata and
discovery call bodies live in ``hub.metadata_calls`` (spec 0030
pass 0), which receives the ``HfApi`` instance constructed here; the
download call sites stay in this module.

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
provenance is pinned in spec 0022. The ``model_info(..., revision=...)``
facts (spec 0024) are carried with the call in ``hub.metadata_calls``.
"""

import logging
import time
from collections.abc import Callable
from pathlib import Path

from huggingface_hub import HfApi, hf_hub_download, try_to_load_from_cache

from llm_preserver.hub import client_versions, metadata_calls
from llm_preserver.hub.errors import MAPPED_EXCEPTIONS, PullUserError, map_hub_exception
from llm_preserver.hub.http_path import (
    chunk_size_for,
    is_http_size_refusal,
    plain_http_refusal_message,
    run_capped,
    run_plain_http_retry,
)
from llm_preserver.hub.progress_bridge import transfer_tqdm_class
from llm_preserver.hub.throttled_bar import download_bar_class, make_throttle
from llm_preserver.hub.types import RepoInfo, RequestedTransport, TransferSink
from llm_preserver.hub_discovery import HubPager, ModelSummary, RelationType
from llm_preserver.rate import MaxRate

logger = logging.getLogger(__name__)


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

        See ``metadata_calls.fetch_repo_info``, which holds the body.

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
        return metadata_calls.fetch_repo_info(self._api, repo_id, revision)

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
                ``PullUserError`` for a file over the HTTP limit when the
                client is on plain HTTP (a cap, ``HF_HUB_DISABLE_XET``,
                or no ``hf-xet``).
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
        except ValueError as exc:
            # Spec 0030 checkpoint 4: on an all-plain-HTTP pull the client's
            # size refusal is a bare ValueError; without this it escaped as
            # a traceback.
            if not is_http_size_refusal(exc):
                raise
            raise PullUserError(plain_http_refusal_message(filename)) from exc
        return Path(local)

    def requested_transport(self) -> RequestedTransport:
        """The transport an ordinary ``download`` asks for (spec 0030).

        See ``client_versions.requested_transport``, which holds the rule.
        """
        return client_versions.requested_transport(capped=self._throttle is not None)

    def download_plain_http(
        self,
        repo_id: str,
        filename: str,
        revision: str,
        dest_dir: Path,
        progress: TransferSink | None = None,
    ) -> Path:
        """Re-fetch one file over plain HTTP, past any local copy (spec 0030).

        The retry after a SHA-256 mismatch on the client's default path.
        Xet is off for the call and ``force_download=True`` makes the
        client fetch from the network rather than reuse a staged or
        cached copy, which may be the corrupt one. Uncapped, the client's
        own read size is kept; capped, the cap paces the transfer at its
        own read size, as for any capped download.

        Args:
            repo_id: Exact hub repo id (``namespace/repo``).
            filename: Repo-relative file to fetch.
            revision: The pinned commit hash.
            dest_dir: Staging directory to download into.
            progress: Receives network bytes as they arrive, or None.

        Returns:
            The path of the downloaded file inside ``dest_dir``.

        Raises:
            PullHttpLimitError: The file is over the plain-HTTP limit.
            PullError: The fault-domain mapping of any client failure.
        """
        bar = download_bar_class(progress, self._throttle)
        try:
            local = run_plain_http_retry(
                lambda: hf_hub_download(
                    repo_id=repo_id,
                    filename=filename,
                    revision=revision,
                    local_dir=dest_dir,
                    force_download=True,
                    tqdm_class=bar,
                ),
                filename,
                self._chunk_size or None,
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

    def search_models(self, query: str) -> HubPager:
        """Free-text hub search — the hub's relevance order, verbatim.

        See ``metadata_calls.search_models``.
        """
        return metadata_calls.search_models(self._api, query)

    def list_children(self, repo_id: str, relation: RelationType) -> HubPager:
        """One relation's model-tree children, hub-sorted by downloads.

        See ``metadata_calls.list_children``.
        """
        return metadata_calls.list_children(self._api, repo_id, relation)

    def model_summary(self, repo_id: str) -> ModelSummary:
        """Light single-repo facts for parent-chain hops.

        See ``metadata_calls.model_summary``.

        Raises:
            PullError: The fault-domain mapping of any client failure
                (a 404 is the user-input domain).
        """
        return metadata_calls.model_summary(self._api, repo_id)
