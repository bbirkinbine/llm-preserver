"""``sources add``: declare a repo and fetch it bare (spec 0031 1, 6, 9, 9a).

``add`` declares *and* fetches, so one command leaves the repo usable
offline. Before writing anything it checks that git is usable, that an
existing repo at the layout path was not altered outside the tool, and
that ``git ls-remote`` answers for the URL. It fetches first and writes
the ``sources.json`` entry last, so an ``add`` interrupted between the
two is finished by the next ``add``. A repo already declared, whose bare repo is on disk, is a
no-op that touches neither the network nor the archive (ADR 0005 rule
6: ``ok: true`` with ``changed: false``).
"""

import logging
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from llm_preserver.archive_marker import (
    ArchiveError,
    ArchiveNeedsMigrationError,
    raise_marker_for_sources,
    require_archive,
    require_sources_layout,
)
from llm_preserver.envelope import NextCommand
from llm_preserver.sources.errors import SourceArchiveError, SourceUserError
from llm_preserver.sources.git import LOCAL_TIMEOUT, run_git
from llm_preserver.sources.models import SourceEntry, SourcesFile, utc_now
from llm_preserver.sources.refs import fetch_repo, ls_remote
from llm_preserver.sources.repo_config import require_tool_config
from llm_preserver.sources.store import (
    hold_claim,
    load_sources,
    require_real_dirs,
    update_sources,
)
from llm_preserver.sources.urls import (
    UrlPolicy,
    key_from_layout_path,
    layout_path,
    parse_source_url,
)

logger = logging.getLogger(__name__)

EventSink = Callable[[str, dict[str, object]], None]
"""``(event, fields)``: progress for stderr, rendered by the caller."""

REPO_CONFIG = (("gc.auto", "0"), ("fetch.prune", "false"))
"""Set in every bare repo: the tool never triggers gc or pruning."""


@dataclass
class AddResult:
    """What ``add_source`` did; the envelope's ``data``.

    Attributes:
        url: The declared URL (as first supplied when already declared).
        path: The bare repo's absolute path.
        changed: True when this run fetched or declared anything (or,
            under ``plan``, would have).
        plan: True for a ``--plan`` run, which wrote nothing.
    """

    url: str
    path: str
    changed: bool
    plan: bool

    def to_dict(self) -> dict[str, object]:
        """The envelope's ``data``."""
        return {"url": self.url, "path": self.path, "changed": self.changed, "plan": self.plan}


def add_source(
    root: Path,
    url: str,
    *,
    policy: UrlPolicy | None = None,
    plan: bool = False,
    on_event: EventSink | None = None,
) -> AddResult:
    """Declare ``url`` in ``sources.json`` and fetch it into the archive.

    Args:
        root: The archive root.
        url: An anonymous ``https://<host>/<owner>/<repo>`` URL.
        policy: Accepted URL schemes; HTTPS-only when None.
        plan: Report what would happen; write nothing, fetch nothing.
        on_event: Receives fetch start and end events.

    Returns:
        The declared URL, the bare repo's path, and whether anything
        changed.

    Raises:
        SourceError: With the exit code of the refusal (1 archive, 2 URL,
            3 environment or held claim, 4 fetch, 5 an altered repo).
    """
    emit = on_event if on_event is not None else _no_event
    root = root.absolute()  # git runs from '/', so every path it gets is absolute
    require_write_gate(root)
    parsed = parse_source_url(url, policy)
    declared = load_sources(root)
    refuse_case_collision(declared, parsed.key, parsed.url)
    entry = find_entry(declared, parsed.key)
    repo = root / layout_path(parsed.key)
    require_real_dirs(root, repo)
    if entry is not None and is_bare_repo(repo):
        return AddResult(url=entry.url, path=str(repo.absolute()), changed=False, plan=plan)
    if plan:
        require_layout(root)
        return AddResult(url=parsed.url, path=str(repo.absolute()), changed=True, plan=True)
    # Nothing is written before these pass: a missing git, an altered
    # repo left by an earlier add, or a typo'd URL leaves the archive as
    # it was (criteria 1 and 9).
    require_layout(root)
    require_tool_config(repo, policy)
    ls_remote(parsed.url, policy)
    raise_marker(root)
    with hold_claim(repo, parsed.url, "add"):
        init_bare_repo(repo, policy)
        emit("fetch-start", {"url": parsed.url, "path": str(repo.absolute())})
        fetch_repo(repo, parsed.url, policy)
        emit("fetch-end", {"url": parsed.url, "path": str(repo.absolute())})
        update_sources(root, lambda current: record_fetched(current, parsed.key, parsed.url))
    logger.info("added source %s at %s", parsed.url, repo)
    return AddResult(url=parsed.url, path=str(repo.absolute()), changed=True, plan=False)


def require_write_gate(root: Path) -> None:
    """The strict archive gate, as a ``SourceArchiveError`` (exit 1)."""
    try:
        require_archive(root)
    except ArchiveError as exc:
        raise SourceArchiveError(str(exc)) from exc


def raise_marker(root: Path) -> None:
    """Raise the marker to 3 before a write under ``sources/``.

    Raises:
        SourceArchiveError: A marker-1 archive (``migrate`` in ``next``),
            or the marker could not be written.
    """
    _marker_step(root, raise_marker_for_sources)


def require_layout(root: Path) -> None:
    """The marker check of :func:`raise_marker`, writing nothing (for ``--plan``).

    Raises:
        SourceArchiveError: A marker-1 archive (``migrate`` in ``next``),
            or one the write gate refuses.
    """
    _marker_step(root, require_sources_layout)


def _marker_step(root: Path, step: Callable[[Path], object]) -> None:
    """Run a marker check or write, as a ``SourceArchiveError`` (exit 1)."""
    try:
        step(root)
    except ArchiveNeedsMigrationError as exc:
        migrate = NextCommand(
            argv=["llm-preserver", "migrate", str(root)],
            why="convert the models/ layout so sources can be added",
        )
        raise SourceArchiveError(str(exc), next_steps=[migrate]) from exc
    except ArchiveError as exc:
        raise SourceArchiveError(str(exc)) from exc


def find_entry(declared: SourcesFile, key: str) -> SourceEntry | None:
    """The declared entry whose layout key is ``key``, or None."""
    for entry in declared.sources:
        if key_from_layout_path(entry.path) == key:
            return entry
    return None


def refuse_case_collision(declared: SourcesFile, key: str, shown: str) -> None:
    """Refuse a key that differs from a declared one only by case (exit 2).

    A case-insensitive filesystem sees one directory for both.
    """
    for entry in declared.sources:
        other = key_from_layout_path(entry.path)
        if other is not None and other != key and other.casefold() == key.casefold():
            raise SourceUserError(
                f"refusing {shown}: it differs only by letter case from the declared "
                f"source {entry.url}, and a case-insensitive filesystem would see one "
                "directory for both"
            )


def is_bare_repo(repo: Path) -> bool:
    """True when ``repo`` is a real directory that already holds a bare repo."""
    return repo.is_dir() and not repo.is_symlink() and (repo / "HEAD").is_file()


def init_bare_repo(repo: Path, policy: UrlPolicy | None) -> None:
    """Create (or revisit) a bare repo with gc and pruning off.

    ``--template=`` (empty) installs no sample hooks.

    Raises:
        SourceError: git failed, or is missing or too old.
    """
    if repo.is_symlink():
        raise SourceArchiveError(f"{repo} is a symlink; refusing to write through it")
    steps = [["init", "--quiet", "--bare", "--template=", str(repo)]]
    steps += [["--git-dir", str(repo), "config", key, value] for key, value in REPO_CONFIG]
    for args in steps:
        result = run_git(args, timeout=LOCAL_TIMEOUT, policy=policy)
        if result.returncode != 0:
            raise SourceArchiveError(
                f"cannot prepare the bare repo at {repo}: {result.stderr.strip() or 'git failed'}"
            )


def record_fetched(current: SourcesFile, key: str, url: str) -> None:
    """Declare ``url`` (or stamp a re-fetched entry's sync time) after a fetch.

    A successful fetch clears the entry's recorded sync failure (spec
    0034 criterion 1); ``add`` and a pin's submodule fetch both call this.
    """
    now = utc_now()
    entry = find_entry(current, key)
    if entry is None:
        current.sources.append(
            SourceEntry(url=url, path=layout_path(key), added_at=now, last_synced_at=now)
        )
    else:
        entry.last_synced_at = now
        entry.last_sync_failure = None


def _no_event(event: str, fields: dict[str, object]) -> None:
    """The default sink: drop the event."""
