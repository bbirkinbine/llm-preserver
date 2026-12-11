"""The submodule closure walk behind ``sources pin`` (spec 0031 criteria 3, 9c).

Each commit in the closure is pinned in its own repo, then its gitlinks
are followed. A submodule repo nobody declared yet is checked with a
read-only ``ls-remote``, created, fetched, and declared, like ``add``; a
declared one is fetched only when it lacks the linked commit. A link
that cannot be followed (a URL the policy refuses, a fetch that fails,
a commit upstream no longer has) is collected, never raised, so every
pin already made is kept.

Claims: every repo the walk writes is claimed (activity ``pin``) the
first time it is reached and held until the walk ends. A repo is never
claimed twice: ``pull_claim`` reads a second claim from the same pid as
a leftover and would clear the live one, which a submodule cycle
(A -> B -> A) would otherwise do.

``sources.json`` stores, per pin, only its direct links as ``commit``
references plus the links it could not follow; each submodule repo
holds its own pin entry, so the full closure is derived. The walk is
iterative (an explicit stack), so no closure depth can exhaust Python's
recursion limit. The result types and the ``sources.json`` recorder
live in :mod:`llm_preserver.sources.pin_records`.
"""

import contextlib
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from llm_preserver.references import Reference
from llm_preserver.sources.add import (
    find_entry,
    init_bare_repo,
    is_bare_repo,
    record_fetched,
    refuse_case_collision,
)
from llm_preserver.sources.errors import SourceError
from llm_preserver.sources.models import SOURCES_SCHEMA_VERSION, UnresolvedLink
from llm_preserver.sources.pin_records import (
    PinnedCommit,
    UnfetchableLink,
    record_pin,
    unfetchable,
)
from llm_preserver.sources.pin_refs import has_commit, pinned_refs, tag_refusal, write_pin_ref
from llm_preserver.sources.refs import fetch_repo, ls_remote
from llm_preserver.sources.repo_config import require_tool_config
from llm_preserver.sources.store import (
    hold_claim,
    load_sources,
    require_real_dirs,
    update_sources,
)
from llm_preserver.sources.submodules import SubmoduleLink, submodule_links
from llm_preserver.sources.urls import UrlPolicy, layout_path, parse_source_url

EventSink = Callable[[str, dict[str, object]], None]


@dataclass
class _Frame:
    """One commit on the walk's stack: its links and what following them found."""

    key: str
    sha: str
    links: list[SubmoduleLink]
    next_link: int = 0
    references: list[Reference] = field(default_factory=list)
    unresolved: list[UnresolvedLink] = field(default_factory=list)


@dataclass(frozen=True)
class _Reached:
    """A link's repo, ready for its commit to be pinned (or, in a plan, not yet)."""

    url: str
    key: str
    present: bool


class ClosureWalk:
    """One ``pin`` run's walk: what it pinned, what it could not follow.

    Attributes:
        pinned: Every commit reached, in the order reached.
        unfetchable: Every link that could not be followed.
    """

    def __init__(
        self,
        root: Path,
        policy: UrlPolicy | None,
        *,
        plan: bool,
        on_event: EventSink | None,
    ) -> None:
        """Prepare a walk over the archive at ``root`` (absolute)."""
        self.root = root
        self.policy = policy
        self.plan = plan
        self.on_event = on_event
        self.pinned: list[PinnedCommit] = []
        self.unfetchable: list[UnfetchableLink] = []
        self._seen: set[tuple[str, str]] = set()
        self._claimed: set[str] = set()
        self._stack = contextlib.ExitStack()

    def run(self, url: str, key: str, sha: str) -> None:
        """Pin ``sha`` (present in ``key``'s repo) and walk its closure.

        Every claim taken is released when this returns or raises.

        Raises:
            SourceError: The root repo's claim is held (exit 3), or a
                write to it or to ``sources.json`` failed.
        """
        with self._stack:
            self._claim(key, url)
            self._pin(url, key, sha)

    def _repo(self, key: str) -> Path:
        return self.root / layout_path(key)

    def _claim(self, key: str, url: str) -> None:
        """Claim ``key``'s repo unless this walk already holds it (or plans)."""
        if self.plan or key in self._claimed:
            return
        self._stack.enter_context(hold_claim(self._repo(key), url, "pin"))
        self._claimed.add(key)

    def _pin(self, url: str, key: str, sha: str) -> None:
        """Pin ``sha`` and its closure, depth-first, with an explicit stack.

        Not recursive: upstream data decides how deep a closure goes,
        and a chain deeper than Python's recursion limit would raise
        ``RecursionError`` mid-walk. The order matches a recursive walk:
        each commit is pinned when first reached, its links are followed
        in tree order (a link's subtree before the next link), and its
        ``sources.json`` entry is written once its whole subtree is done.
        """
        if (key, sha) in self._seen:
            return
        stack = [self._enter(url, key, sha)]
        while stack:
            frame = stack[-1]
            if frame.next_link == len(frame.links):
                stack.pop()
                self._record(frame)
                continue
            link = frame.links[frame.next_link]
            frame.next_link += 1
            child = self._follow(frame, link)
            if child is not None:
                stack.append(self._enter(*child))

    def _enter(self, url: str, key: str, sha: str) -> "_Frame":
        """Pin ``sha`` in ``key``'s repo (unless held) and read its links."""
        self._seen.add((key, sha))
        repo = self._repo(key)
        held = pinned_refs(repo, self.policy).get(sha) == sha
        if not held and not self.plan:
            write_pin_ref(repo, sha, self.policy)
        self.pinned.append(PinnedCommit(url=url, sha=sha, created=not held))
        links = submodule_links(repo, sha, url, policy=self.policy)
        return _Frame(key=key, sha=sha, links=links)

    def _follow(self, frame: "_Frame", link: SubmoduleLink) -> tuple[str, str, str] | None:
        """Reach ``link``; return ``(url, key, sha)`` to descend into, if any."""
        reached = self._reach(link)
        if isinstance(reached, UnfetchableLink):
            self.unfetchable.append(reached)
            frame.unresolved.append(
                UnresolvedLink(
                    path=reached.path, url=reached.url, sha=reached.sha, reason=reached.reason
                )
            )
            return None
        frame.references.append(
            Reference(
                kind="commit",
                target=reached.url,
                pin=link.sha,
                target_schema_version=SOURCES_SCHEMA_VERSION,
            )
        )
        if (reached.key, link.sha) in self._seen:
            return None
        if reached.present:
            return reached.url, reached.key, link.sha
        # A plan cannot see past a commit it has not fetched.
        self._seen.add((reached.key, link.sha))
        self.pinned.append(PinnedCommit(url=reached.url, sha=link.sha, created=True))
        return None

    def _record(self, frame: "_Frame") -> None:
        """Write ``frame``'s pin entry (its direct links) to ``sources.json``."""
        if self.plan:
            return
        update_sources(
            self.root,
            lambda current: record_pin(
                current, frame.key, frame.sha, frame.references, frame.unresolved
            ),
        )

    def _reach(self, link: SubmoduleLink) -> _Reached | UnfetchableLink:
        """Make ``link``'s commit present in its own repo, or say why not."""
        if link.reason is not None:
            return unfetchable(link, link.reason)
        try:
            parsed = parse_source_url(link.url, self.policy)
            declared = load_sources(self.root)
            refuse_case_collision(declared, parsed.key, parsed.url)
            entry = find_entry(declared, parsed.key)
            url = entry.url if entry is not None else parsed.url
            repo = self._repo(parsed.key)
            require_real_dirs(self.root, repo)
            known = entry is not None and is_bare_repo(repo)
            if self.plan:
                return self._predict(link, url, parsed.key, known)
            if not known:
                require_tool_config(repo, self.policy)
                ls_remote(url, self.policy)  # nothing is written for a typo'd or gone URL
                self._claim(parsed.key, url)
                init_bare_repo(repo, self.policy)
                self._fetch(repo, url, parsed.key)
            else:
                self._claim(parsed.key, url)
                require_tool_config(repo, self.policy)
                if not has_commit(repo, link.sha, self.policy):
                    self._fetch(repo, url, parsed.key)
            if not has_commit(repo, link.sha, self.policy):
                refused_tag = tag_refusal(repo, link.sha, self.policy)
                if refused_tag is not None:
                    return unfetchable(link, f"the gitlink names {refused_tag}")
                return unfetchable(
                    link,
                    f"commit {link.sha} is not in {url} (every branch and tag was fetched); "
                    "upstream may have rewritten it away",
                )
        except SourceError as exc:
            return unfetchable(link, str(exc), exc.exit_code)
        return _Reached(url=url, key=parsed.key, present=True)

    def _predict(
        self, link: SubmoduleLink, url: str, key: str, known: bool
    ) -> _Reached | UnfetchableLink:
        """A plan's read-only answer for ``link``: what is on disk, nothing fetched.

        A repo the archive holds must pass the config check, and a
        gitlink naming a tag object it holds is unfetchable, as a real
        pin would find. A commit not on disk yet is one the pin would
        fetch.

        Raises:
            SourceError: The config check failed, or git did; the
                caller lists the link as unfetchable.
        """
        if not known:
            return _Reached(url=url, key=key, present=False)
        repo = self._repo(key)
        require_tool_config(repo, self.policy)
        if has_commit(repo, link.sha, self.policy):
            return _Reached(url=url, key=key, present=True)
        refused_tag = tag_refusal(repo, link.sha, self.policy)
        if refused_tag is not None:
            return unfetchable(link, f"the gitlink names {refused_tag}")
        return _Reached(url=url, key=key, present=False)

    def _fetch(self, repo: Path, url: str, key: str) -> None:
        """Fetch ``url`` into ``repo`` and declare or stamp its entry."""
        if self.on_event is not None:
            self.on_event("fetch-start", {"url": url, "path": str(repo)})
        fetch_repo(repo, url, self.policy)
        if self.on_event is not None:
            self.on_event("fetch-end", {"url": url, "path": str(repo)})
        update_sources(self.root, lambda current: record_fetched(current, key, url))
