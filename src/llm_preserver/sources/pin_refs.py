"""Pin refs and the objects they hold (spec 0031 criteria 3 and 8).

A pin is ``refs/llm-preserver/pinned/<sha>`` (:data:`PIN_PREFIX`) and
must point at a commit object itself, never at an annotated tag that
peels to one. ``pin`` refuses a tag object's id and names the commit it
points to; ``verify`` reports a pin ref whose target is not a commit.
Split from :mod:`llm_preserver.sources.refs`, which fetches and
compares refs.
"""

from pathlib import Path

from llm_preserver.sources.errors import SourceArchiveError
from llm_preserver.sources.git import LOCAL_TIMEOUT, run_git
from llm_preserver.sources.refs import PIN_PREFIX, snapshot_refs
from llm_preserver.sources.urls import UrlPolicy


def pin_ref(sha: str) -> str:
    """The tool ref that holds ``sha`` (lowercase 40-hex)."""
    return PIN_PREFIX + sha


def has_commit(repo: Path, sha: str, policy: UrlPolicy | None = None) -> bool:
    """True when the full SHA ``sha`` names a commit object in ``repo``.

    The object ``sha`` names must itself be a commit: an annotated tag
    that points at one does not count (criterion 3 refuses tags), so a
    pin ref never points at a tag object. A full 40-hex name is read as
    an object id, never as a ref, so an upstream branch named like the
    SHA cannot stand in for it.

    Raises:
        SourceEnvError: git is missing, too old, or timed out.
    """
    return object_type(repo, sha, policy) == "commit"


def object_type(repo: Path, sha: str, policy: UrlPolicy | None = None) -> str | None:
    """The type of the object ``sha`` names in ``repo`` (no peeling), or None.

    Raises:
        SourceEnvError: git is missing, too old, or timed out.
    """
    result = run_git(
        ["--git-dir", str(repo), "cat-file", "-t", "--end-of-options", sha],
        timeout=LOCAL_TIMEOUT,
        policy=policy,
    )
    kind = result.stdout.strip()
    return kind if result.returncode == 0 and kind else None


def peeled_commit(repo: Path, sha: str, policy: UrlPolicy | None = None) -> str | None:
    """The commit a tag object ``sha`` points to (through nested tags), or None.

    Raises:
        SourceEnvError: git is missing, too old, or timed out.
    """
    # ``sha`` is a 40-hex object id at every caller (a validated pin
    # argument or a gitlink from the tree), so it cannot read as an option.
    result = run_git(
        ["--git-dir", str(repo), "rev-parse", "--verify", "--quiet", f"{sha}^{{commit}}"],
        timeout=LOCAL_TIMEOUT,
        policy=policy,
    )
    peeled = result.stdout.strip()
    return peeled if result.returncode == 0 and peeled else None


def tag_refusal(repo: Path, sha: str, policy: UrlPolicy | None = None) -> str | None:
    """Why ``sha`` cannot be pinned when it names a tag object, else None.

    The reason names the commit the tag points to, so the caller can
    pin that instead.

    Raises:
        SourceEnvError: git is missing, too old, or timed out.
    """
    if object_type(repo, sha, policy) != "tag":
        return None
    peeled = peeled_commit(repo, sha, policy)
    target = f"it points to commit {peeled}" if peeled else "it points to no commit"
    return f"{sha} is an annotated tag object, not a commit; {target}"


def pinned_refs(repo: Path, policy: UrlPolicy | None = None) -> dict[str, str]:
    """The repo's pin refs as ``{sha in the refname: object id it points at}``.

    Raises:
        SourceArchiveError: git could not list the refs.
        SourceEnvError: git is missing, too old, or timed out.
    """
    return {
        name.removeprefix(PIN_PREFIX): oid
        for name, oid in snapshot_refs(repo, policy).items()
        if name.startswith(PIN_PREFIX)
    }


def write_pin_ref(repo: Path, sha: str, policy: UrlPolicy | None = None) -> None:
    """Point ``refs/llm-preserver/pinned/<sha>`` at ``sha``.

    Raises:
        SourceArchiveError: git refused the update.
        SourceEnvError: git is missing, too old, or timed out.
    """
    result = run_git(
        [
            "--git-dir",
            str(repo),
            "update-ref",
            "-m",
            "llm-preserver pin",
            "--end-of-options",
            pin_ref(sha),
            sha,
        ],
        timeout=LOCAL_TIMEOUT,
        policy=policy,
    )
    if result.returncode != 0:
        raise SourceArchiveError(
            f"cannot write {pin_ref(sha)} in {repo}: {result.stderr.strip() or 'git failed'}"
        )
