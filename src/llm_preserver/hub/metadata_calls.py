"""Metadata and discovery calls on the Hugging Face client.

Split out of ``hub.client`` (spec 0030 pass 0) to keep that module
under the 300-line cap. Every function here takes the ``HfApi``
instance ``HubClient`` constructed, so the client stays the only place
an ``HfApi`` is built, and the download call sites
(``hf_hub_download``, ``try_to_load_from_cache``) stay in
``hub.client`` where the contract tests patch them.

Auth is ambient: no token arguments are passed and nothing reads or
logs the token value.

API facts (``model_info`` fields) were first verified against
``huggingface_hub`` 1.23.0. They were requalified on 2026-09-21 against
the supported 1.26.0 floor and then-locked 1.32.0 client, and on
2026-10-08 against the locked 1.33.0 client using the official
Apache-2.0 docs at
https://huggingface.co/docs/huggingface_hub/package_reference/hf_api.
Discovery listing facts were requalified in the same matrix; full
provenance is pinned in spec 0022. ``model_info(..., revision=...)``
(the request path quotes the revision with ``safe=''``, so branch names
containing ``/`` pass verbatim) was verified on 2026-10-20 against the
same v1.33.0 reference and installed source; provenance in spec 0024.
"""

from collections.abc import Iterator

from huggingface_hub import HfApi
from huggingface_hub.hf_api import ExpandModelProperty_T

from llm_preserver.hub.errors import MAPPED_EXCEPTIONS, PullHubError, map_hub_exception
from llm_preserver.hub.resolved_commit import require_resolved_commit
from llm_preserver.hub.types import RepoFile, RepoInfo
from llm_preserver.hub_discovery import HubPager, ModelSummary, RelationType, summarize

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


def fetch_repo_info(api: HfApi, repo_id: str, revision: str | None = None) -> RepoInfo:
    """Fetch repo metadata in one ``model_info`` call.

    ``files_metadata=True`` supplies file sizes for selection and
    hub-declared LFS SHA256s for ``verified`` provenance. With a
    ``revision`` (spec 0024) the inventory is read at that branch,
    tag, or commit, and the returned ``commit`` is the full SHA it
    resolved to — the only form that reaches downloads and records.

    Args:
        api: The client's ``HfApi`` instance.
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
            info = api.model_info(repo_id, files_metadata=True)
        else:
            info = api.model_info(repo_id, revision=revision, files_metadata=True)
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


def summaries(
    source: Iterator[object], relation: RelationType | None = None
) -> Iterator[ModelSummary]:
    """Yield normalized summaries, mapping lazy-iteration failures.

    ``list_models`` is a cursor iterator — HTTP fires during
    iteration, so the fault-domain mapping must wrap the loop,
    not just the call.

    Args:
        source: The hub's lazy model listing.
        relation: The model-tree relation the listing was filtered
            by, or None for a free-text search.

    Yields:
        One normalized summary per listed model.

    Raises:
        PullError: The fault-domain mapping of any client failure.
    """
    try:
        for model in source:
            yield summarize(model, relation)
    except MAPPED_EXCEPTIONS as exc:
        raise map_hub_exception(exc) from exc


def search_models(api: HfApi, query: str) -> HubPager:
    """Free-text hub search — the hub's relevance order, verbatim.

    No ``sort`` is requested: re-ordering is the hub's judgment or
    nobody's (spec 0006 no-ranking invariant).

    Args:
        api: The client's ``HfApi`` instance.
        query: The search text, passed to the hub unchanged.

    Returns:
        A pager over the hub's results.
    """
    source = api.list_models(search=query, expand=_DISCOVERY_EXPAND)
    return HubPager(summaries(source))


def list_children(api: HfApi, repo_id: str, relation: RelationType) -> HubPager:
    """One relation's model-tree children, hub-sorted by downloads.

    Ordering by a stated hub fact keeps the listing useful for
    popular bases (hundreds of children) without the tool ranking.

    Args:
        api: The client's ``HfApi`` instance.
        repo_id: The parent repo id.
        relation: Which model-tree relation to list.

    Returns:
        A pager over the children, in the hub's download order.
    """
    source = api.list_models(
        filter=f"base_model:{relation}:{repo_id}",
        sort="downloads",
        expand=_DISCOVERY_EXPAND,
    )
    return HubPager(summaries(source, relation))


def model_summary(api: HfApi, repo_id: str) -> ModelSummary:
    """Light single-repo facts for parent-chain hops.

    A renamed repo comes back under its post-rename id (the hub
    redirects); the caller compares against what it asked for.

    Args:
        api: The client's ``HfApi`` instance.
        repo_id: The repo to summarize.

    Returns:
        The repo's summary.

    Raises:
        PullError: The fault-domain mapping of any client failure
            (a 404 is the user-input domain).
    """
    try:
        info = api.model_info(repo_id, expand=_DISCOVERY_EXPAND)
    except MAPPED_EXCEPTIONS as exc:
        raise map_hub_exception(exc) from exc
    return summarize(info)
