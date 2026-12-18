"""Everything a pull decides before any weight bytes move (spec 0005).

``prepare_pull`` runs the shared front half of every pull — resolve
the tree, apply the selection rules, plan the downloads,
evaluate advisories, total the sizes, read free disk — and returns it
as one value. ``pull_model`` executes a preparation after the size
confirmation; ``pull --plan`` renders one and exits. One code path is
what makes the printed plan match what a real pull does.
"""

import dataclasses
import logging
import shutil
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from llm_preserver.archive import require_archive
from llm_preserver.hub import HubClientProtocol, PullUserError, RepoFile, RepoInfo
from llm_preserver.hub.http_path import exceeds_http_limit
from llm_preserver.layout import (
    model_dir_for,
    require_migrated_archive,
    split_repo_id,
    staging_dir_for,
)
from llm_preserver.pull_advisory import Advisory, advisories_for, archived_hub_repos
from llm_preserver.pull_decline import EVERY_WEIGHT_DECLINED, PullDeclined
from llm_preserver.pull_home import ConfirmCallback, load_existing_record
from llm_preserver.pull_marker import require_no_marker_collision
from llm_preserver.pull_metadata import fetch_adapter_base, resolved_base_model
from llm_preserver.pull_plan import PlannedDownload, PullPlan, plan_downloads
from llm_preserver.pull_preflight import already_staged_bytes, total_selected_size
from llm_preserver.pull_replace import require_replace_patterns_match
from llm_preserver.pull_scope import ScopeClaim
from llm_preserver.records import AcquisitionScope, ArtifactFormat, ModelRecord
from llm_preserver.revision_guard import require_archived_commit
from llm_preserver.selection import (
    checked_target_path,
    infer_format_subdir,
    require_case_distinct_targets,
    require_nondoc_selection,
    select_files,
    selects_all_weights,
)

logger = logging.getLogger(__name__)

STAGING_DIRNAME = ".staging"


@dataclass(frozen=True)
class PullPreparation:
    """A pull's full decision state, computed before any bytes move."""

    repo_id: str
    info: RepoInfo
    creator: str
    name: str
    model_dir: Path
    subdir: ArtifactFormat
    selected: list[RepoFile]
    plan: PullPlan
    needed_bytes: int
    disk_free: int
    advisories: list[Advisory]
    staging_dir: Path
    select_all: bool
    # Defaulted fields sit outside the report tests' constructor
    # contract: record is carried for pull_model's execute half;
    # adapter_config_fetched marks the one adjudicated exception to
    # "--plan downloads nothing" so the report can say so.
    record: ModelRecord | None = None
    adapter_config_fetched: bool = False
    # Spec 0029: files a capped pull leaves out because the plain HTTP
    # path refuses them. Never in plan.to_download; selected keeps them.
    deferred: tuple[PlannedDownload, ...] = ()

    @property
    def covered_count(self) -> int:
        """The selection this run answers for: selected minus deferred (spec 0029)."""
        return len(self.selected) - len(self.deferred)

    @property
    def scope_claim(self) -> ScopeClaim | None:
        """What this pull, once complete, may claim about scope (spec 0041).

        None when a capped whole-repo pull deferred files: it is then
        neither the whole repo nor a selection anyone made.
        """
        if not self.select_all:
            return ScopeClaim(AcquisitionScope(scope="selective", revision=self.info.commit))
        if self.deferred:
            return None
        # A snapshot keeps the tree verbatim, so no doc is relocated.
        paths = frozenset(
            checked_target_path(self.subdir, self.repo_id, file.path, relocate_docs=False)
            for file in self.selected
        )
        return ScopeClaim(AcquisitionScope(scope="whole-repo", revision=self.info.commit), paths)


def _defer_over_http_limit(plan: PullPlan) -> tuple[PullPlan, tuple[PlannedDownload, ...]]:
    """Split the plain-HTTP-refused files off a plan's downloads (spec 0029).

    Only the to-download set is split: an archived or adopted file is
    never fetched, so it is never deferred.

    Args:
        plan: The plan ``plan_downloads`` returned.

    Returns:
        The plan without the over-limit downloads, and those downloads
        in plan order.
    """
    deferred = tuple(p for p in plan.to_download if exceeds_http_limit(p.repo_file.size))
    if not deferred:
        return plan, ()
    kept = [p for p in plan.to_download if not exceeds_http_limit(p.repo_file.size)]
    return dataclasses.replace(plan, to_download=kept), deferred


def prepare_pull(
    archive_root: Path,
    repo_id: str,
    client: HubClientProtocol,
    *,
    include: Sequence[str],
    repo_info: RepoInfo | None = None,
    refresh_docs: bool = False,
    replace: Sequence[str] = (),
    select_all: bool = False,
    confirm: ConfirmCallback,
    pin_archived_commit: bool = False,
    defer_over_http_limit: bool = False,
) -> PullPreparation:
    """Resolve, select, group, plan, and advise — download nothing.

    Asks ``confirm`` the plan-affecting question (every-weight); the
    size confirmation belongs to the caller. When the plan finds
    nothing to download and nothing to adopt, no question is asked at
    all (spec 0014). Does not
    raise on insufficient disk — the caller compares ``needed_bytes``
    against ``disk_free`` and picks its own refusal.

    Args:
        archive_root: An initialized archive root.
        repo_id: Exact hub repo id (``namespace/repo``) — never fuzzy.
        client: The hub seam (real ``HubClient`` or a test double).
        include: fnmatch patterns selecting files; docs always ride.
            Ignored under ``select_all``.
        repo_info: Pre-fetched repo metadata — spec 0003 mandates one
            metadata call per pull; None fetches it here.
        refresh_docs: Plan replacements for changed upstream doc files.
        replace: ``--replace`` patterns: plan replacements for matching
            changed non-weight files (spec 0027).
        select_all: Full snapshot: the selection is the whole tree.
        confirm: Yes/no callback for the plan-affecting questions.
        pin_archived_commit: The pull named a ``--revision`` (spec
            0024): refuse when the target artifact is recorded at a
            different commit, rather than merge two trees.
        defer_over_http_limit: A capped pull (spec 0029): leave files the
            plain HTTP path refuses out of the downloads, into
            ``deferred``, before anything is counted or asked.

    Returns:
        The pull's complete decision state.

    Raises:
        PullError: User-input or hub-side faults found while planning.
        ArchiveError: If ``archive_root`` is not a usable archive.
        UnmigratedArchiveError: If the archive still holds pre-ADR-0003
            directories; it must be converted before it takes content.
    """
    require_archive(archive_root)
    # Before any hub call: a pull into an unconverted archive would
    # create the publisher's directory while the same repo's files still
    # sat under another one (spec 0017 criteria 23-25).
    require_migrated_archive(archive_root)
    info = repo_info if repo_info is not None else client.repo_info(repo_id)
    if not info.files:
        raise PullUserError(f"{repo_id} has no files at revision {info.commit}: nothing to archive")
    # Rename-resolve the declared base once so the advisories speak the
    # hub's current name (adjudicated 2026-07-13). It no longer decides
    # anything about *where* files land — under ADR 0003 the
    # destination is a pure function of the repo id the human typed —
    # so it is advisory only.
    info = dataclasses.replace(info, base_model=resolved_base_model(client, info.base_model))
    if select_all:
        selected = list(info.files)
    else:
        selected = select_files(info.files, include)
        require_nondoc_selection(selected, info.files, repo_id, include)
    require_case_distinct_targets(selected)
    require_no_marker_collision(selected)
    require_replace_patterns_match(selected, replace)
    subdir = infer_format_subdir([f.path for f in selected], repo_id)
    # One directory per source repo (ADR 0003): the destination is the
    # repo id, verbatim. No inference, no prompt, no metadata call —
    # and so no way for two source repos to share a tree, which is why
    # spec 0004's single-snapshot-source guard is gone with it.
    model_dir = model_dir_for(archive_root, repo_id)
    record = load_existing_record(model_dir)
    if pin_archived_commit:
        # Before plan_downloads, so this stop speaks before the narrower
        # doc and weight immutability stops that a mixed tree can trip.
        require_archived_commit(record, subdir, info.commit, repo_id)
    plan = plan_downloads(
        selected,
        subdir,
        model_dir,
        record,
        repo_id=repo_id,
        commit=info.commit,
        refresh_docs=refresh_docs,
        replace=replace,
        relocate_docs=not select_all,  # snapshots keep the tree verbatim
    )
    # Spec 0029: right after planning, so archived and adoptable files
    # are never deferred, and every count, question and byte total below
    # sees only what this run will fetch.
    deferred: tuple[PlannedDownload, ...] = ()
    if defer_over_http_limit:
        plan, deferred = _defer_over_http_limit(plan)
    # Ask only when there is work to do (spec 0014): with nothing to
    # download and nothing to adopt, y reaches the no-op and N aborts —
    # both no-ops — so no answer can change the outcome. The grouping
    # question that used to lead here is gone: ADR 0003 leaves nothing
    # about the destination to ask.
    if (
        (plan.to_download or plan.adopted or plan.recovered)
        and not select_all
        and selects_all_weights(info.files, selected)
        and not confirm(f"selection covers every weight file in {repo_id}; pull them all?")
    ):
        raise PullDeclined(EVERY_WEIGHT_DECLINED)
    staging_dir = staging_dir_for(archive_root, repo_id)
    adapter_base, adapter_config_fetched = fetch_adapter_base(client, repo_id, info)
    advisories = advisories_for(
        info.files,
        selected,
        record,
        repo_id=repo_id,
        base_model=info.base_model,
        adapter_base=adapter_base,
        archived_repos=archived_hub_repos(archive_root),
    )
    # Only the files this run must fetch count, and bytes already in
    # staging (interrupted-pull leftovers the client reuses) are not
    # charged twice.
    needed, _ = total_selected_size([planned.repo_file for planned in plan.to_download])
    needed = max(needed - already_staged_bytes(staging_dir, plan.to_download), 0)
    owner, repo = split_repo_id(repo_id)
    return PullPreparation(
        repo_id=repo_id,
        info=info,
        creator=owner,
        name=repo,
        model_dir=model_dir,
        subdir=subdir,
        selected=selected,
        plan=plan,
        needed_bytes=needed,
        disk_free=shutil.disk_usage(archive_root).free,
        advisories=advisories,
        staging_dir=staging_dir,
        select_all=select_all,
        record=record,
        adapter_config_fetched=adapter_config_fetched,
        deferred=deferred,
    )
