"""Pointing a bare repo's ``HEAD`` at the upstream's default branch.

Split from :mod:`llm_preserver.sources.refs` (spec 0034) to keep that
module under 300 lines; :func:`llm_preserver.sources.refs.fetch_repo`
calls :func:`follow_default_branch` after every successful fetch.
"""

import logging
from pathlib import Path

from llm_preserver.sources.errors import SourceEnvError
from llm_preserver.sources.git import LOCAL_TIMEOUT, run_git, run_network_git
from llm_preserver.sources.urls import UrlPolicy

logger = logging.getLogger(__name__)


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
