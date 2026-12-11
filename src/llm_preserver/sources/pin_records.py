"""What a ``sources pin`` walk produces (spec 0031 criterion 3).

The per-commit and per-link results the envelope reports, and the
``sources.json`` update that records one pinned commit with its direct
links. Split from :mod:`llm_preserver.sources.pin_walk`, which drives
the walk.
"""

from dataclasses import dataclass

from llm_preserver.references import Reference
from llm_preserver.sources.add import find_entry
from llm_preserver.sources.models import SourcePin, SourcesFile, UnresolvedLink, utc_now
from llm_preserver.sources.submodules import SubmoduleLink

UPSTREAM_FAULT = 4
"""An unfetchable link's default fault: upstream's side (criterion 9b)."""

SEVERITY = {UPSTREAM_FAULT: 0, 3: 1, 5: 2}
"""Rank of each fault a partial closure can exit with; higher wins."""


@dataclass(frozen=True)
class PinnedCommit:
    """One commit the closure holds.

    Attributes:
        url: The declared URL of the repo holding it.
        sha: The commit, lowercase 40-hex.
        created: True when this run made (or, under ``plan``, would
            make) its pin; False when the pin was already there.
    """

    url: str
    sha: str
    created: bool

    def to_dict(self) -> dict[str, object]:
        """``{url, sha, created}`` for the envelope."""
        return {"url": self.url, "sha": self.sha, "created": self.created}


@dataclass(frozen=True)
class UnfetchableLink:
    """A submodule link the closure could not follow.

    Attributes:
        path: The gitlink's path in its parent's tree.
        url: The submodule URL (resolved, userinfo redacted), or empty
            when ``.gitmodules`` names none.
        sha: The gitlinked commit.
        reason: Why it was not followed.
        exit_code: The fault behind it: 5 (the link's repo failed the
            config check), 3 (its claim is held, or another
            local-environment fault), or 4 (anything else, upstream's
            side). Not in the envelope's ``unfetchable`` entries; the
            run's exit code carries it (pass 2 decision A).
    """

    path: str
    url: str
    sha: str
    reason: str
    exit_code: int = UPSTREAM_FAULT

    def to_dict(self) -> dict[str, object]:
        """``{path, url, sha, reason}`` for the envelope."""
        return {"path": self.path, "url": self.url, "sha": self.sha, "reason": self.reason}


def unfetchable(
    link: SubmoduleLink, reason: str, exit_code: int = UPSTREAM_FAULT
) -> UnfetchableLink:
    """``link`` as an :class:`UnfetchableLink` that could not be followed for ``reason``.

    ``exit_code`` is the refusal's own code; only 5 and 3 are kept, and
    any other code is an upstream fault (4).
    """
    fault = exit_code if exit_code in SEVERITY else UPSTREAM_FAULT
    return UnfetchableLink(
        path=link.path, url=link.url, sha=link.sha, reason=reason, exit_code=fault
    )


def partial_exit_code(links: list[UnfetchableLink]) -> int:
    """The exit code for a closure missing ``links``: the most severe fault, 0 if none.

    5 (a repo failed the config check) over 3 (a held claim or another
    local-environment fault) over 4 (upstream), per pass 2 decision A.
    """
    if not links:
        return 0
    return max((link.exit_code for link in links), key=SEVERITY.__getitem__)


def record_pin(
    current: SourcesFile,
    key: str,
    sha: str,
    references: list[Reference],
    unresolved: list[UnresolvedLink],
) -> None:
    """Add (or refresh) ``sha``'s pin entry with its direct links."""
    entry = find_entry(current, key)
    if entry is None:  # pragma: no cover - the walk only pins declared repos
        return
    for existing in entry.pins:
        if existing.sha == sha:
            existing.submodules = list(references)
            existing.unresolved = list(unresolved)
            return
    entry.pins.append(
        SourcePin(
            sha=sha,
            pinned_at=utc_now(),
            submodules=list(references),
            unresolved=list(unresolved),
        )
    )
