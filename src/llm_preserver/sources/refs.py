"""Fetching, ref snapshots, and the moves between them (spec 0031 criterion 2).

``sync`` reports what a fetch moved as ``{ref, old, new}`` with full
refnames, ``old`` None for a new ref, computed by comparing the refs
before and after. A ``--plan`` compares the local refs with
``git ls-remote`` output instead, which fetches no objects.

The tool's own refs live under ``refs/llm-preserver/``, outside
``refs/heads/`` and ``refs/tags/``, so no fetch refspec can reach them:
no upstream branch or tag, in any letter case, can move a pin, and an
upstream tag named ``llm-preserver`` cannot collide with the tool's ref
directory (spec 0031 criterion 2, Checkpoint 1 amendment 1).
"""

import logging
from dataclasses import dataclass
from pathlib import Path

from llm_preserver.envelope import redact_userinfo
from llm_preserver.render import clean_text
from llm_preserver.sources.errors import (
    SourceArchiveError,
    SourceEnvError,
    SourceError,
    SourceFetchError,
)
from llm_preserver.sources.git import LOCAL_TIMEOUT, run_git, run_network_git
from llm_preserver.sources.urls import UrlPolicy

logger = logging.getLogger(__name__)

TOOL_NAMESPACE = "refs/llm-preserver/"
"""Where the tool keeps its own refs (pins at ``pinned/<sha>``)."""
PIN_PREFIX = TOOL_NAMESPACE + "pinned/"
"""``refs/llm-preserver/pinned/<sha>`` holds a pinned commit (criterion 3)."""
FETCHED_PREFIXES = ("refs/heads/", "refs/tags/")

# git-fetch(1), https://git-scm.com/docs/git-fetch, retrieved 2026-12-10
# (manual last updated in git 2.56.0; git's documentation is GPL-2.0,
# consulted and paraphrased here, not copied). A refspec is
# [+]<src>:<dst>; the '+' forces a non-fast-forward update, and one '*'
# in each side maps every matching ref by substitution. --no-tags turns
# off automatic tag following, so only the refspecs decide what arrives.
# Pruning is off unless --prune or fetch.prune asks for it; the page
# documents --prune but not --no-prune, which is the "--no-" negation
# git's option parser gives every boolean option (gitcli(7)), passed so
# no config can turn pruning on. --no-write-fetch-head skips FETCH_HEAD;
# --no-auto-maintenance skips the "git maintenance run --auto" a fetch
# otherwise ends with.
FETCH_REFSPECS = ("+refs/heads/*:refs/heads/*", "+refs/tags/*:refs/tags/*")
"""Every branch and tag, forced (upstream may rewrite them); nothing
else, so :data:`TOOL_NAMESPACE` is never a fetch target."""


@dataclass(frozen=True)
class MovedRef:
    """One ref a fetch created or moved.

    Attributes:
        ref: The full refname (``refs/heads/main``).
        old: What it pointed at before, or None for a new ref.
        new: What it points at now.
    """

    ref: str
    old: str | None
    new: str

    def to_dict(self) -> dict[str, object]:
        """``{ref, old, new}`` for the envelope."""
        return {"ref": self.ref, "old": self.old, "new": self.new}


def snapshot_refs(repo: Path, policy: UrlPolicy | None = None) -> dict[str, str]:
    """Every ref in the bare repo ``repo`` as ``{refname: object id}``.

    Raises:
        SourceArchiveError: git could not list the repo's refs.
        SourceEnvError: git is missing, too old, or timed out.
    """
    result = run_git(
        [
            "--git-dir",
            str(repo),
            "for-each-ref",
            "--format=%(refname) %(objectname)",
        ],
        timeout=LOCAL_TIMEOUT,
        policy=policy,
    )
    if result.returncode != 0:
        raise SourceArchiveError(
            f"cannot list the refs of {repo}: {result.stderr.strip() or 'git failed'}"
        )
    refs: dict[str, str] = {}
    for line in result.stdout.splitlines():
        name, _, oid = line.partition(" ")
        if name and oid:
            refs[name] = oid
    return refs


def diff_refs(before: dict[str, str], after: dict[str, str]) -> list[MovedRef]:
    """Refs that are new or point somewhere else in ``after``, sorted by name.

    A ref missing from ``after`` is not reported: fetches never prune,
    so nothing this tool runs deletes a ref.
    """
    return [
        MovedRef(ref=name, old=before.get(name), new=oid)
        for name, oid in sorted(after.items())
        if before.get(name) != oid
    ]


def parse_ls_remote(text: str) -> dict[str, str]:
    """The branch and tag refs in ``git ls-remote`` output.

    Peeled lines (``^{}``) and refs outside ``refs/heads/`` and
    ``refs/tags/`` are skipped: they are not what the fetch refspecs
    would write.
    """
    refs: dict[str, str] = {}
    for line in text.splitlines():
        oid, _, name = line.partition("\t")
        name = name.strip()
        if not oid or not name or name.endswith("^{}"):
            continue
        if not name.startswith(FETCHED_PREFIXES):
            continue
        refs[name] = oid.strip()
    return refs


def planned_moves(local: dict[str, str], remote: dict[str, str]) -> list[MovedRef]:
    """What a fetch would move: remote refs the local repo lacks or differs on."""
    return diff_refs(local, remote)


_UNREACHABLE_HINTS = (
    "could not resolve host",
    "could not resolve proxy",
    "failed to connect",
    "couldn't connect",
    "connection refused",
    "connection timed out",
    "operation timed out",
    "network is unreachable",
    "no route to host",
    "temporary failure in name resolution",
)
"""git/curl phrases (``LC_ALL=C``) that mean the host was never reached."""


def fetch_repo(repo: Path, url: str, policy: UrlPolicy | None = None) -> None:
    """Fetch every branch and tag of ``url`` into the bare repo ``repo``.

    Never prunes, never auto-follows tags (only the refspecs decide
    what arrives), never writes
    ``FETCH_HEAD``, and never starts automatic maintenance.

    Raises:
        SourceEnvError: git is missing or too old, the host was
            unreachable, or the fetch timed out (exit 3).
        SourceFetchError: The fetch failed for any other reason (exit 4).
    """
    result = run_network_git(
        [
            "--git-dir",
            str(repo),
            "fetch",
            "--no-tags",
            "--no-prune",
            "--no-write-fetch-head",
            "--no-auto-maintenance",
            "--end-of-options",
            url,
            *FETCH_REFSPECS,
        ],
        policy=policy,
    )
    if result.returncode != 0:
        raise fetch_failure(url, result.stderr)
    follow_default_branch(repo, url, policy)


def follow_default_branch(repo: Path, url: str, policy: UrlPolicy | None = None) -> None:
    """Point the bare repo's ``HEAD`` at the upstream's default branch.

    ``git init --bare`` under the tool's isolated config names
    ``master``, so plain ``git log`` failed in an archived repo whose
    upstream default is ``main`` (found in live use, 2026-12-10). A
    fetch does not move ``HEAD``; this asks the upstream which branch
    its ``HEAD`` names and repoints the local one only when that branch
    is a well-formed ``refs/heads/`` name that arrived with the fetch.
    Best effort: any failure leaves ``HEAD`` as it was, because the
    fetch itself already succeeded and ``HEAD`` is only a convenience.
    """
    try:
        listing = run_network_git(
            ["ls-remote", "--symref", "--end-of-options", url, "HEAD"], policy=policy
        )
        if listing.returncode != 0:
            logger.debug("HEAD left alone in %s: ls-remote --symref failed", repo)
            return
        target = _symref_target(listing.stdout)
        if target is None:
            logger.debug("HEAD left alone in %s: upstream named no plain branch", repo)
            return
        exists = run_git(
            ["--git-dir", str(repo), "rev-parse", "--verify", "--quiet", f"{target}^{{commit}}"],
            timeout=LOCAL_TIMEOUT,
        )
        if exists.returncode != 0:
            logger.debug("HEAD left alone in %s: %s did not arrive", repo, target)
            return
        run_git(["--git-dir", str(repo), "symbolic-ref", "HEAD", target], timeout=LOCAL_TIMEOUT)
        logger.debug("HEAD -> %s in %s", target, repo)
    except SourceEnvError as exc:
        logger.debug("HEAD left alone in %s: %s", repo, exc)


def _symref_target(stdout: str) -> str | None:
    """The ``refs/heads/`` ref an ``ls-remote --symref ... HEAD`` names, or None.

    Upstream output is untrusted: only a ``ref: refs/heads/<name>`` line
    for ``HEAD`` whose name passes :func:`_is_plain_branch` is accepted.
    """
    for line in stdout.splitlines():
        head, sep, name = line.partition("\t")
        if not sep or name != "HEAD" or not head.startswith("ref: refs/heads/"):
            continue
        ref = head[len("ref: ") :]
        branch = ref[len("refs/heads/") :]
        if _is_plain_branch(branch):
            return ref
    return None


def _is_plain_branch(branch: str) -> bool:
    """A conservative filter, not git's full branch-name rules.

    The local existence check after it is what guarantees safety: only a
    ref the fetch already accepted can become ``HEAD``.
    """
    if not branch or branch.startswith(("-", ".", "/")) or branch.endswith(("/", ".", ".lock")):
        return False
    if ".." in branch or "@{" in branch or "//" in branch:
        return False
    return not any(ch in branch for ch in " ~^:?*[\\") and all(
        ch.isprintable() and ord(ch) > 31 for ch in branch
    )


def ls_remote(url: str, policy: UrlPolicy | None = None, repo: Path | None = None) -> str:
    """``git ls-remote --refs`` of ``url``: read-only, fetches no objects.

    Args:
        url: The validated source URL.
        policy: Which protocols git may use; HTTPS-only when None.
        repo: The bare repo to run in, or None to run outside any repo
            (``add``'s preflight, before anything exists).

    Returns:
        git's stdout (for :func:`parse_ls_remote`).

    Raises:
        SourceEnvError: git is missing or too old, or the host was
            unreachable (exit 3).
        SourceFetchError: The listing failed otherwise, e.g. no repo at
            ``url`` (exit 4).
    """
    where = ["--git-dir", str(repo)] if repo is not None else []
    result = run_network_git(
        [*where, "ls-remote", "--refs", "--end-of-options", url], policy=policy
    )
    if result.returncode != 0:
        raise fetch_failure(url, result.stderr)
    return result.stdout


def fetch_failure(url: str, stderr: str) -> SourceError:
    """The refusal for a failed fetch or ls-remote of ``url``: exit 3 or 4."""
    lines = [line.strip() for line in stderr.splitlines() if line.strip()]
    # git often ends with advice ("hint:", "Please make sure ..."); the
    # reason is its last fatal:/error: line.
    reasons = [line for line in lines if line.startswith(("fatal:", "error:"))]
    chosen = reasons[-1] if reasons else (lines[-1] if lines else "git gave no reason")
    detail = clean_text(chosen, single_line=True)
    message = f"fetching {redact_userinfo(url)} failed: {detail}"
    lowered = stderr.lower()
    if any(hint in lowered for hint in _UNREACHABLE_HINTS):
        return SourceEnvError(message)
    return SourceFetchError(message)
