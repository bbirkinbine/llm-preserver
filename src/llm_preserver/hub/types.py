"""Hub data types and the client protocol seam.

Pull orchestration and the CLI see only these types plus the
fault-domain errors — never ``huggingface_hub`` objects.
"""

from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Protocol

from llm_preserver.hub_discovery import HubPager, ModelSummary, RelationType

RequestedTransport = Literal["client-default", "http"]
"""The transport a pull asks the client for (spec 0030).

``http`` when the tool knows Xet is off for the call; ``client-default``
when the client chooses per file, invisibly. The record adds
``http-fallback`` for a file archived by the plain-HTTP retry.
"""


@dataclass(frozen=True)
class RepoFile:
    """One file in a hub repo, from the single metadata call.

    Attributes:
        path: Repo-relative filename, verbatim from the hub.
        size: Size in bytes, or None when the hub does not report one.
        sha256: Hub-declared SHA256 (LFS files only); None means the
            hub publishes no hash for this file.
    """

    path: str
    size: int | None
    sha256: str | None


@dataclass(frozen=True)
class RepoInfo:
    """Repo metadata needed for selection, grouping, and the record.

    Attributes:
        commit: The resolved commit hash the file list was read at —
            the pin every pull records (a branch name is a moving
            pointer, not provenance).
        files: Every file in the repo at that commit.
        base_model: The model card's ``base_model``, used to group a
            quant repo under its canonical model; None when absent.
        pipeline_tag: The repo's ``pipeline_tag``, recorded verbatim.
        license: The model card's license label, or None.
    """

    commit: str
    files: list[RepoFile]
    base_model: str | None
    pipeline_tag: str | None
    license: str | None


class TransferSink(Protocol):
    """Receives network byte counts while a download is in flight.

    Called from the download client's own progress thread; an
    implementation must be thread-safe and must not raise (spec 0026).
    """

    def add_transfer_bytes(self, n: int) -> None:
        """Count ``n`` network bytes; negative when a retry restarts."""
        ...


class HubClientProtocol(Protocol):
    """Structural seam between pull orchestration and hub access.

    Implementations raise the fault-domain ``Pull*Error`` exceptions;
    the real client maps ``huggingface_hub`` exceptions internally via
    ``map_hub_exception``.
    """

    def repo_info(self, repo_id: str, revision: str | None = None) -> RepoInfo:
        """Fetch repo metadata at ``revision`` (default branch when None)."""
        ...

    def download(
        self,
        repo_id: str,
        filename: str,
        revision: str,
        dest_dir: Path,
        progress: TransferSink | None = None,
    ) -> Path:
        """Download one file at ``revision`` into ``dest_dir``.

        ``progress``, when given, receives network bytes as they arrive
        (``pull --progress``, spec 0026).
        """
        ...

    def cached_locally(self, repo_id: str, filename: str, revision: str) -> bool:
        """Whether the local Hugging Face cache holds this file at this commit.

        A local lookup, no network; never raises (spec 0026 criterion 3).
        """
        ...

    def requested_transport(self) -> RequestedTransport:
        """The transport an ordinary ``download`` asks for (spec 0030)."""
        ...

    def download_plain_http(
        self,
        repo_id: str,
        filename: str,
        revision: str,
        dest_dir: Path,
        progress: TransferSink | None = None,
    ) -> Path:
        """Re-fetch one file over plain HTTP past any local copy (spec 0030).

        Raises ``PullHttpLimitError`` for a file over the plain-HTTP limit.
        """
        ...

    def search_models(self, query: str) -> HubPager:
        """Free-text hub search, the hub's relevance order, paged."""
        ...

    def list_children(self, repo_id: str, relation: RelationType) -> HubPager:
        """Model-tree children of one relation, hub-sorted by downloads."""
        ...

    def model_summary(self, repo_id: str) -> ModelSummary:
        """Light single-repo facts for parent-chain hops."""
        ...
