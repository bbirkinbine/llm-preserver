"""``sources pin``: hold an exact commit and its submodule closure (spec 0031 3).

A pin is ``refs/llm-preserver/pinned/<sha>`` in the commit's bare repo,
outside both fetch refspecs, so no upstream rewrite can move or delete
it. ``pin`` accepts only a full 40-hex SHA (either case, stored
lowercase) of a commit already fetched; anything else is refused at
exit 2 before anything is written, with the ``sync`` or ``add`` that
would fix it in ``next``. It then follows the commit's submodules into
their own repos, recursively (:mod:`llm_preserver.sources.pin_walk`). A
link that cannot be followed is listed in ``unfetchable`` and every pin
already made is kept; the run exits with the most severe fault among
those links: 5 (a submodule repo failed the config check) over 3 (its
claim is held, or another local-environment fault) over 4 (upstream).
Re-pinning re-walks the closure and fetches only what is missing.

``--plan`` checks the same refusals of the request (exit 2), reads the
closure that is already on disk, and writes and fetches nothing. It
predicts and never fails: links it would not fetch are listed as
unfetchable with ``complete`` false, and it exits 0. A later pairings spec will call
:func:`pin_source` too.
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from llm_preserver.envelope import NextCommand
from llm_preserver.references import normalize_full_sha
from llm_preserver.render import clean_text
from llm_preserver.sources.add import (
    find_entry,
    is_bare_repo,
    raise_marker,
    require_layout,
    require_write_gate,
)
from llm_preserver.sources.errors import SourceArchiveError, SourceUserError
from llm_preserver.sources.pin_records import PinnedCommit, UnfetchableLink, partial_exit_code
from llm_preserver.sources.pin_refs import has_commit, tag_refusal
from llm_preserver.sources.pin_walk import ClosureWalk
from llm_preserver.sources.repo_config import require_tool_config
from llm_preserver.sources.store import load_sources, require_real_dirs
from llm_preserver.sources.urls import UrlPolicy, layout_path, parse_source_url

EventSink = Callable[[str, dict[str, object]], None]

__all__ = ["PinResult", "PinnedCommit", "UnfetchableLink", "pin_source"]


@dataclass
class PinResult:
    """What ``pin_source`` did; the envelope's ``data``.

    Attributes:
        url: The declared URL of the pinned repo.
        sha: The pinned commit, lowercase.
        plan: True for a ``--plan`` run, which wrote nothing.
        pinned: Every commit in the closure, the requested one first.
        unfetchable: Every link that could not be followed.
    """

    url: str
    sha: str
    plan: bool
    pinned: list[PinnedCommit] = field(default_factory=list)
    unfetchable: list[UnfetchableLink] = field(default_factory=list)

    @property
    def complete(self) -> bool:
        """True when every link in the closure was followed."""
        return not self.unfetchable

    @property
    def exit_code(self) -> int:
        """0 for a complete closure or any plan; else the most severe link fault.

        5 (a submodule repo failed the config check) over 3 (its claim
        is held, or another local-environment fault) over 4 (upstream).
        A plan predicts and never fails (pass 2 decisions A and B).
        """
        return 0 if self.plan else partial_exit_code(self.unfetchable)

    def to_dict(self) -> dict[str, object]:
        """The envelope's ``data``."""
        return {
            "url": self.url,
            "sha": self.sha,
            "pinned": [commit.to_dict() for commit in self.pinned],
            "unfetchable": [link.to_dict() for link in self.unfetchable],
            "complete": self.complete,
            "plan": self.plan,
        }


def pin_source(
    root: Path,
    url: str,
    sha: str,
    *,
    policy: UrlPolicy | None = None,
    plan: bool = False,
    on_event: EventSink | None = None,
) -> PinResult:
    """Pin ``sha`` in ``url``'s bare repo, then its submodule closure.

    Args:
        root: The archive root.
        url: A declared source URL (matched by layout key).
        sha: A full 40-hex commit SHA, either case.
        policy: Accepted URL schemes; HTTPS-only when None.
        plan: Report the closure already on disk; write and fetch nothing.
        on_event: Receives fetch start and end events for submodules.

    Returns:
        Every commit pinned and every link that could not be followed.

    Raises:
        SourceError: A refusal before any pin is made: the archive (1),
            a URL that is invalid or not declared, or a SHA that is not
            a full SHA of a fetched commit (2), git or a held claim
            (3), an altered repo (5).
    """
    root = root.absolute()  # git runs from '/', so every path it gets is absolute
    require_write_gate(root)
    parsed = parse_source_url(url, policy)
    full = _full_sha(sha)
    entry = find_entry(load_sources(root), parsed.key)
    if entry is None:
        add = NextCommand(
            argv=["llm-preserver", "sources", "add", parsed.url, str(root)],
            why="declare and fetch it first",
        )
        raise SourceUserError(f"{parsed.url} is not a declared source", next_steps=[add])
    repo = root / layout_path(parsed.key)
    require_real_dirs(root, repo)
    if not is_bare_repo(repo):
        add = NextCommand(
            argv=["llm-preserver", "sources", "add", entry.url, str(root)],
            why="fetch the missing bare repo again",
        )
        raise SourceArchiveError(f"the bare repo at {repo} is missing", next_steps=[add])
    require_tool_config(repo, policy)
    refused_tag = tag_refusal(repo, full, policy)
    if refused_tag is not None:
        raise SourceUserError(f"refusing {refused_tag}; pin that commit instead")
    if not has_commit(repo, full, policy):
        sync = NextCommand(
            argv=["llm-preserver", "sources", "sync", str(root), "--url", entry.url],
            why="fetch upstream's latest branches and tags, then pin again",
        )
        raise SourceUserError(
            f"{full} is not a commit in the archived copy of {entry.url}; "
            "only a commit already fetched can be pinned",
            next_steps=[sync],
        )
    if plan:
        require_layout(root)
    else:
        raise_marker(root)
    walk = ClosureWalk(root, policy, plan=plan, on_event=on_event)
    walk.run(entry.url, parsed.key, full)
    return PinResult(
        url=entry.url,
        sha=full,
        plan=plan,
        pinned=walk.pinned,
        unfetchable=walk.unfetchable,
    )


def _full_sha(sha: str) -> str:
    """``sha`` lowercased, or a refusal naming what a pin needs (exit 2)."""
    try:
        return normalize_full_sha(sha)
    except ValueError:
        shown = clean_text(sha, single_line=True)
        raise SourceUserError(
            f"refusing {shown!r}: a pin takes a full 40-hex commit SHA, not an abbreviated "
            "SHA, a branch, or a tag"
        ) from None
