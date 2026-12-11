"""The engine-source half of ``verify`` (spec 0031 criterion 8).

For every repo ``sources.json`` declares: its stored ``path`` must be a
``sources/<host>/<owner>/<repo>.git`` path of real directories; the
bare repo must exist; its config must pass the criterion 9 allowlist
(checked before any other git call, and named by key, never value);
it must pass ``git fsck`` (skipped by ``quick``); and every pin it
records must have its ``refs/llm-preserver/pinned/<sha>`` ref pointing
at that commit, with the commit object present (checked by ``quick``
too). Repo directories under ``sources/`` that nothing declares are
reported and left in place.

Information that is never a problem (pass 2 decision C): pin refs that
``sources.json`` does not record (a ``sources pin`` stopped before it
recorded them), and recorded pins with unresolved submodule links.

A repo git cannot check (an fsck that times out, say) is recorded as
not checked, by name, and the pass goes on to the next repo: one slow
repo never hides another repo's damage. Its pins are still checked.

Read-only: never fetches, never writes, and creates nothing in an
archive that has no ``sources/``.
"""

import os
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from llm_preserver.archive_marker import ArchiveError, require_readable_archive
from llm_preserver.render import clean_text
from llm_preserver.sources.add import is_bare_repo
from llm_preserver.sources.errors import SourceArchiveError, SourceEnvError, SourceError
from llm_preserver.sources.git import run_git
from llm_preserver.sources.listing import undeclared_repo_dirs
from llm_preserver.sources.models import SourceEntry
from llm_preserver.sources.pin_refs import has_commit, pinned_refs
from llm_preserver.sources.repo_config import require_tool_config
from llm_preserver.sources.store import read_sources, require_real_dirs, sources_root
from llm_preserver.sources.urls import key_from_layout_path

FSCK_TIMEOUT = 6 * 3600.0
"""Seconds before an fsck is stopped: a large repo on a NAS is slow."""

_FSCK_DETAIL_LINES = 3


@dataclass(frozen=True)
class SourceProblem:
    """One thing wrong with a declared source.

    Attributes:
        url: The declared URL of the repo concerned.
        pin: The pinned SHA concerned, or None for a repo-wide problem.
        detail: What failed.
    """

    url: str
    pin: str | None
    detail: str


@dataclass
class SourceCheck:
    """One declared repo's outcome.

    Attributes:
        url: The declared URL.
        path: The bare repo's absolute path.
        pins: How many pins ``sources.json`` records for it.
        problems: Everything wrong with it; empty when intact.
        unchecked: Why a check could not run (git timed out or is
            missing); empty when every check ran.
        unrecorded_pins: SHAs of pin refs ``sources.json`` does not
            record, as a ``sources pin`` stopped before recording
            leaves them (information, never a problem).
        partial_pins: ``(sha, count)`` for each recorded pin with
            ``count`` unresolved submodule links (information).
    """

    url: str
    path: str
    pins: int
    problems: list[SourceProblem] = field(default_factory=list)
    unchecked: list[str] = field(default_factory=list)
    unrecorded_pins: list[str] = field(default_factory=list)
    partial_pins: list[tuple[str, int]] = field(default_factory=list)


@dataclass
class SourcesReport:
    """The source half of a verify run.

    Attributes:
        present: True when the archive has a ``sources/`` directory.
        quick: True when ``fsck`` was skipped.
        repos: One outcome per declared repo, in declaration order.
        undeclared: Absolute paths of repo directories under
            ``sources/`` that ``sources.json`` does not declare
            (informational, like unrecorded files in a model directory).
    """

    present: bool
    quick: bool
    repos: list[SourceCheck] = field(default_factory=list)
    undeclared: list[str] = field(default_factory=list)

    @property
    def problems(self) -> list[SourceProblem]:
        """Every problem across every repo (any one makes verify exit 5)."""
        return [problem for repo in self.repos for problem in repo.problems]

    @property
    def unchecked(self) -> list[SourceCheck]:
        """Repos with a check that could not run (verify exits 3 if no problems)."""
        return [repo for repo in self.repos if repo.unchecked]


def verify_sources(
    root: Path,
    *,
    quick: bool = False,
    on_repo: Callable[[SourceCheck], None] | None = None,
) -> SourcesReport:
    """Check every declared source repo and its pins, offline.

    Args:
        root: The archive root.
        quick: Skip ``git fsck``; still check every pin.
        on_repo: Called with each repo's outcome as it completes.

    Returns:
        The per-repo outcomes and the undeclared repo directories. A
        repo git could not check (missing, too old, timed out) has its
        reason in ``unchecked``; the other repos are still checked.

    Raises:
        SourceArchiveError: The archive fails the read gate, or
            ``sources.json`` is unreadable, invalid, or needs a newer
            reader than this tool (exit 1, never 5).
    """
    root = root.absolute()  # git runs from '/', so every path it gets is absolute
    try:
        require_readable_archive(root)
    except ArchiveError as exc:
        raise SourceArchiveError(str(exc)) from exc
    report = SourcesReport(present=os.path.lexists(sources_root(root)), quick=quick)
    if not report.present:
        return report
    entries = read_sources(root).sources
    for entry in entries:
        try:
            check = _check_repo(root, entry, quick)
        except SourceEnvError as exc:
            check = SourceCheck(url=entry.url, path=str(root / entry.path), pins=len(entry.pins))
            check.unchecked.append(clean_text(str(exc), single_line=True))
        report.repos.append(check)
        if on_repo is not None:
            on_repo(check)
    report.undeclared = undeclared_repo_dirs(root, {entry.path for entry in entries})
    return report


def _check_repo(root: Path, entry: SourceEntry, quick: bool) -> SourceCheck:
    repo = root / entry.path
    check = SourceCheck(url=entry.url, path=str(repo), pins=len(entry.pins))

    def problem(detail: str, pin: str | None = None) -> SourceCheck:
        check.problems.append(
            SourceProblem(url=entry.url, pin=pin, detail=clean_text(detail, single_line=True))
        )
        return check

    if key_from_layout_path(entry.path) is None:
        return problem(
            f"sources.json gives {entry.path!r}, not a sources/<host>/<owner>/<repo>.git"
        )
    try:
        require_real_dirs(root, repo)
        if not is_bare_repo(repo):
            return problem(f"the bare repo at {repo} is missing")
        require_tool_config(repo)
    except SourceArchiveError as exc:
        return problem(str(exc))
    except SourceError as exc:
        if exc.exit_code != 5:
            raise
        return problem(str(exc))
    if not quick:
        try:
            failure = _fsck(repo)
        except SourceEnvError as exc:
            check.unchecked.append(clean_text(f"git fsck did not finish: {exc}", single_line=True))
        else:
            if failure is not None:
                problem(f"git fsck failed: {failure}")
    try:
        held = pinned_refs(repo)
    except SourceArchiveError as exc:
        return problem(str(exc))
    for pin in entry.pins:
        actual = held.get(pin.sha)
        if actual is None:
            problem(f"the pin ref refs/llm-preserver/pinned/{pin.sha} is missing", pin.sha)
        elif actual != pin.sha:
            problem(f"the pin ref points at {actual}, not the pinned commit", pin.sha)
        elif not has_commit(repo, pin.sha):
            problem("the pinned commit object is missing or not a commit", pin.sha)
    recorded = {pin.sha for pin in entry.pins}
    check.unrecorded_pins = sorted(sha for sha in held if sha not in recorded)
    check.partial_pins = [(pin.sha, len(pin.unresolved)) for pin in entry.pins if pin.unresolved]
    return check


def _fsck(repo: Path) -> str | None:
    """Run ``git fsck`` on ``repo``; None when it passes, else what it said.

    git-fsck(1), https://git-scm.com/docs/git-fsck, retrieved 2026-12-10
    (manual last updated in git 2.53.0; GPL-2.0 documentation, consulted
    and paraphrased): ``--no-dangling`` drops the report of objects
    nothing references, and ``--no-progress`` keeps progress off stderr.
    Each finding has a severity (error, warn, info, ignore; a few are
    fatal), adjustable by ``fsck.<msg-id>`` config, which the repo
    config allowlist keeps out. The page does not document the exit
    status. Observed in-session on 2026-12-10 with git 2.53.0 and an
    isolated config (``GIT_CONFIG_GLOBAL=/dev/null``,
    ``GIT_CONFIG_NOSYSTEM=1``): a bare repo whose only finding is a
    warn-level ``zeroPaddedFilemode`` tree prints the warning and exits
    0, so such a historical finding does not fail this check. This
    check trusts git's exit status; other git versions are unobserved.

    Raises:
        SourceEnvError: git is missing or too old, or fsck ran past
            :data:`FSCK_TIMEOUT` (the caller records the repo as not
            checked and goes on).
    """
    result = run_git(
        ["--git-dir", str(repo), "fsck", "--no-dangling", "--no-progress"],
        timeout=FSCK_TIMEOUT,
    )
    if result.returncode == 0:
        return None
    lines = [line.strip() for line in (result.stderr + "\n" + result.stdout).splitlines()]
    said = [line for line in lines if line][:_FSCK_DETAIL_LINES]
    return "; ".join(said) if said else f"exit status {result.returncode}"
