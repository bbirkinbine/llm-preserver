"""``sources sync``: refresh declared repos, never prune (spec 0031 criterion 2).

Each repo is fetched under its own claim (activity ``sync``) with the
no-prune refspecs, and its moved refs are reported as ``{ref, old,
new}`` from the refs before and after. A failing repo is listed with its
reason and the rest still sync; the run's exit code is the first
failing repo's. A repo whose config fails the allowlist is refused at
exit 5 before git touches it (:mod:`llm_preserver.sources.repo_config`).
When the fetch succeeded but its ``last_synced_at`` could not be
written, the repo keeps its ``moved`` list and reports ``stamp_error``.
A failure of a well-formed entry (spec 0034 criterion 1: a missing bare
repo, the repo-config check, a fetch error or timeout; never a repo
another run holds) is recorded as its ``last_sync_failure``
(:mod:`llm_preserver.sources.sync_record`); one that cannot be written
keeps its exit code and sets ``record_error``.
An undeclared ``--url`` is refused at exit 2 before anything is fetched.

``--plan`` compares the local refs with ``git ls-remote`` (no objects
fetched) and writes nothing: no claim, no marker, no ``sources.json``.
"""

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from llm_preserver.envelope import NextCommand
from llm_preserver.sources.add import (
    find_entry,
    is_bare_repo,
    raise_marker,
    require_write_gate,
)
from llm_preserver.sources.errors import (
    SourceArchiveError,
    SourceClaimHeldError,
    SourceError,
    SourceUserError,
)
from llm_preserver.sources.models import SourceEntry, SourcesFile
from llm_preserver.sources.refs import (
    MovedRef,
    diff_refs,
    fetch_repo,
    ls_remote,
    parse_ls_remote,
    planned_moves,
    snapshot_refs,
)
from llm_preserver.sources.repo_config import require_tool_config
from llm_preserver.sources.store import hold_claim, load_sources, require_real_dirs
from llm_preserver.sources.sync_record import record_sync, record_sync_failure
from llm_preserver.sources.urls import (
    UrlPolicy,
    key_from_layout_path,
    layout_path,
    parse_source_url,
)

logger = logging.getLogger(__name__)

EventSink = Callable[[str, dict[str, object]], None]


@dataclass
class SyncedRepo:
    """One repo's sync outcome.

    Attributes:
        url: The declared URL.
        path: The bare repo's absolute path.
        moved: Refs the fetch created or moved (or, under ``plan``,
            would).
        error: Why this repo failed, or None.
        stamp_error: Why the fetch's ``last_synced_at`` could not be
            recorded, or None. Set only on success: the fetch itself
            succeeded and ``moved`` stands (criterion 9c).
        record_error: Why the failure's ``last_sync_failure`` could not
            be recorded, or None. Set only alongside ``error``; the
            failure keeps its own exit code (spec 0034).
        exit_code: The failure's exit code; 0 on success. Not part of
            the envelope's per-repo data: the run's ``exit_code`` is.
    """

    url: str
    path: str
    moved: list[MovedRef] = field(default_factory=list)
    error: str | None = None
    stamp_error: str | None = None
    record_error: str | None = None
    exit_code: int = 0

    def to_dict(self) -> dict[str, object]:
        """``{url, path, moved, error, stamp_error, record_error}`` for the envelope."""
        return {
            "url": self.url,
            "path": self.path,
            "moved": [move.to_dict() for move in self.moved],
            "error": self.error,
            "stamp_error": self.stamp_error,
            "record_error": self.record_error,
        }


@dataclass
class SyncResult:
    """What ``sync_sources`` did; the envelope's ``data``.

    Attributes:
        repos: One outcome per synced repo, in declaration order.
        plan: True for a ``--plan`` run, which wrote nothing.
    """

    repos: list[SyncedRepo]
    plan: bool

    @property
    def exit_code(self) -> int:
        """The first failing repo's exit code, or 0."""
        return next((repo.exit_code for repo in self.repos if repo.exit_code), 0)

    def to_dict(self) -> dict[str, object]:
        """The envelope's ``data``."""
        return {"repos": [repo.to_dict() for repo in self.repos], "plan": self.plan}


def sync_sources(
    root: Path,
    *,
    policy: UrlPolicy | None = None,
    urls: list[str] | None = None,
    plan: bool = False,
    on_event: EventSink | None = None,
) -> SyncResult:
    """Fetch every declared repo, or only those ``urls`` name.

    Args:
        root: The archive root.
        policy: Accepted URL schemes; HTTPS-only when None.
        urls: Declared URLs to sync (matched by layout key); every
            declared repo when None or empty.
        plan: Report the moves ``ls-remote`` predicts; write nothing.
        on_event: Receives per-repo start and end events.

    Returns:
        Every selected repo's moves or error.

    Raises:
        SourceError: A refusal before any repo is fetched: the archive
            (exit 1), an undeclared or invalid ``--url`` (exit 2).
    """
    root = root.absolute()  # git runs from '/', so every path it gets is absolute
    require_write_gate(root)
    declared = load_sources(root)
    selected = select_entries(root, declared, urls, policy)
    if selected and not plan:
        raise_marker(root)
    results = [_sync_one(root, entry, policy, plan, on_event) for entry in selected]
    return SyncResult(repos=results, plan=plan)


def select_entries(
    root: Path, declared: SourcesFile, urls: list[str] | None, policy: UrlPolicy | None
) -> list[SourceEntry]:
    """The declared entries ``urls`` name, in declaration order.

    Raises:
        SourceUserError: A URL is invalid or not declared (exit 2).
    """
    if not urls:
        return list(declared.sources)
    keys: set[str] = set()
    for url in urls:
        parsed = parse_source_url(url, policy)
        if find_entry(declared, parsed.key) is None:
            step = NextCommand(
                argv=["llm-preserver", "sources", "add", parsed.url, str(root)],
                why="declare it first",
            )
            raise SourceUserError(f"{parsed.url} is not a declared source", next_steps=[step])
        keys.add(parsed.key)
    return [entry for entry in declared.sources if key_from_layout_path(entry.path) in keys]


def _sync_one(
    root: Path,
    entry: SourceEntry,
    policy: UrlPolicy | None,
    plan: bool,
    on_event: EventSink | None,
) -> SyncedRepo:
    key = key_from_layout_path(entry.path)
    repo = root / entry.path
    outcome = SyncedRepo(url=entry.url, path=str(repo.absolute()))
    if key is None:
        outcome.error = (
            f"sources.json gives {entry.path!r}, not a sources/<host>/<owner>/<repo>.git path"
        )
        outcome.exit_code = 1
        return outcome
    try:
        url = _checked_url(entry, key, policy)
        require_real_dirs(root, repo)
    except SourceError as exc:
        outcome.error = str(exc)
        outcome.exit_code = 1  # a hand-edited or tampered archive: archive-usage
        return outcome
    try:
        if not is_bare_repo(repo):
            raise SourceArchiveError(
                f"the bare repo at {repo} is missing; re-run 'sources add' for {url}"
            )
        require_tool_config(repo, policy)
        if plan:
            outcome.moved = _planned(repo, url, policy)
        else:
            outcome.moved = _fetched(repo, url, policy, on_event)
    except SourceError as exc:
        outcome.error = str(exc)
        outcome.exit_code = exc.exit_code
        # A held claim says nothing about the upstream, so it is not a
        # sync failure; the failure keeps its own exit code either way.
        if not plan and not isinstance(exc, SourceClaimHeldError):
            unrecorded = record_sync_failure(root, key, outcome.error, outcome.exit_code)
            outcome.record_error = None if unrecorded is None else str(unrecorded)
        return outcome
    if not plan:
        stamp = record_sync(root, key)
        if stamp is not None:  # the fetch stands; ``moved`` is kept
            outcome.stamp_error = str(stamp)
            outcome.exit_code = stamp.exit_code
    return outcome


def _checked_url(entry: SourceEntry, key: str, policy: UrlPolicy | None) -> str:
    """``entry.url``, re-validated and matched to the key its ``path`` names.

    ``sources.json`` is archive data a human (or anyone with write
    access) can edit; a URL this tool would refuse, or one naming
    another repo, must not be fetched into this repo.

    Raises:
        SourceArchiveError: The URL is refused or names another repo.
    """
    try:
        parsed = parse_source_url(entry.url, policy)
    except SourceError as exc:
        raise SourceArchiveError(
            f"sources.json gives {entry.path} a URL this tool will not fetch: {exc}"
        ) from exc
    if parsed.key != key:
        raise SourceArchiveError(
            f"sources.json gives {entry.path} the URL {parsed.url}, which belongs at "
            f"{layout_path(parsed.key)}; fix the entry by hand"
        )
    return parsed.url


def _fetched(
    repo: Path,
    url: str,
    policy: UrlPolicy | None,
    on_event: EventSink | None,
) -> list[MovedRef]:
    with hold_claim(repo, url, "sync"):
        if on_event is not None:
            on_event("fetch-start", {"url": url, "path": str(repo.absolute())})
        before = snapshot_refs(repo, policy)
        fetch_repo(repo, url, policy)
        moved = diff_refs(before, snapshot_refs(repo, policy))
        if on_event is not None:
            on_event("fetch-end", {"url": url, "path": str(repo.absolute()), "moved": len(moved)})
    logger.info("synced %s: %d ref(s) moved", url, len(moved))
    return moved


def _planned(repo: Path, url: str, policy: UrlPolicy | None) -> list[MovedRef]:
    remote = parse_ls_remote(ls_remote(url, policy, repo))
    return planned_moves(snapshot_refs(repo, policy), remote)
