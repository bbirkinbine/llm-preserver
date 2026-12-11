"""Engine and dependency commit checks (spec 0033 criterion 3).

Each ``--engine``/``--depends`` commit must be a full SHA of a declared,
fetched source; problems are collected, never raised one at a time.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from llm_preserver.envelope import NextCommand
from llm_preserver.references import normalize_full_sha
from llm_preserver.sources.add import find_entry, is_bare_repo
from llm_preserver.sources.errors import SourceArchiveError, SourceUserError
from llm_preserver.sources.models import SourcesFile
from llm_preserver.sources.pin_refs import has_commit, tag_refusal
from llm_preserver.sources.repo_config import require_tool_config
from llm_preserver.sources.store import require_real_dirs
from llm_preserver.sources.urls import UrlPolicy, layout_path, parse_source_url

from .problems import Findings


@dataclass(frozen=True)
class CheckedCommit:
    """An engine or dependency commit that passed every check.

    Attributes:
        url: The declared URL (as ``sources.json`` holds it).
        key: The source's layout key.
        sha: The full lowercase commit SHA.
    """

    url: str
    key: str
    sha: str


def check_commits(
    root: Path,
    slots: Iterable[tuple[str, str, str]],
    declared: SourcesFile,
    policy: UrlPolicy | None,
    findings: Findings,
) -> list[CheckedCommit]:
    """Check each ``(input text, url, sha)``: declared, full SHA, fetched.

    The input text must already be free of URL userinfo.

    Raises:
        SourceError: A fault of the archive itself: a missing or altered
            bare repo (exit 1 or 5), git missing (exit 3).
    """
    checked: list[CheckedCommit] = []
    seen: set[tuple[str, str]] = set()
    for text, url, sha in slots:
        commit = _check_commit(root, text, url, sha, declared, policy, findings)
        if commit is None:
            continue
        if (commit.key, commit.sha) in seen:
            findings.add(2, text, "this commit is named more than once")
            continue
        seen.add((commit.key, commit.sha))
        checked.append(commit)
    return checked


def _check_commit(
    root: Path,
    text: str,
    url: str,
    sha: str,
    declared: SourcesFile,
    policy: UrlPolicy | None,
    findings: Findings,
) -> CheckedCommit | None:
    try:
        parsed = parse_source_url(url, policy)
    except SourceUserError as exc:
        findings.add(2, text, str(exc))
        return None
    try:
        full = normalize_full_sha(sha)
    except ValueError:
        findings.add(2, text, "a full 40-hex commit SHA is needed, not an abbreviation or a ref")
        full = None
    entry = find_entry(declared, parsed.key)
    if entry is None:
        findings.add(2, text, f"{parsed.url} is not a declared source")
        findings.next_steps.append(
            NextCommand(
                argv=["llm-preserver", "sources", "add", parsed.url, str(root)],
                why="declare and fetch it first",
            )
        )
        return None
    if full is None:
        return None
    repo = root / layout_path(parsed.key)
    require_real_dirs(root, repo)
    if not is_bare_repo(repo):
        raise SourceArchiveError(f"the bare repo at {repo} is missing")
    require_tool_config(repo, policy)
    refused_tag = tag_refusal(repo, full, policy)
    if refused_tag is not None:
        findings.add(2, text, f"refusing {refused_tag}; pair that commit instead")
        return None
    if not has_commit(repo, full, policy):
        findings.add(2, text, f"{full} is not a commit in the archived copy of {entry.url}")
        findings.next_steps.append(
            NextCommand(
                argv=["llm-preserver", "sources", "sync", str(root), "--url", entry.url],
                why="fetch upstream's latest branches and tags, then pair again",
            )
        )
        return None
    return CheckedCommit(url=entry.url, key=parsed.key, sha=full)
