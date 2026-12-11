"""Checked before stored, all at once (spec 0033 criteria 2, 3, 4, 6).

Every check here collects :class:`Problem`\\ s instead of raising on
the first one, so a single refused run lists everything wrong with the
request. An input problem is code 2; an archived file whose on-disk
state disagrees with its record is code 5. :class:`PairingRefusedError`
carries them all and exits 5 when any problem is 5, else 2.

Faults of the archive as a whole (marker, unreadable ``sources.json``,
git missing, an altered bare repo) are not collected: they raise at
once with their own exit codes, as ``sources pin`` does.
"""

import stat
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path

from llm_preserver.envelope import NextCommand, redact_userinfo
from llm_preserver.references import normalize_full_sha
from llm_preserver.render import clean_text
from llm_preserver.sources.add import find_entry, is_bare_repo
from llm_preserver.sources.errors import SourceArchiveError, SourceError, SourceUserError
from llm_preserver.sources.models import SourcesFile
from llm_preserver.sources.pin_refs import has_commit, tag_refusal
from llm_preserver.sources.repo_config import require_tool_config
from llm_preserver.sources.store import require_real_dirs
from llm_preserver.sources.urls import UrlPolicy, layout_path, parse_source_url

from .inputs import RecordBook, ResolvedFile, resolve_file, split_file_arg

MAX_LAUNCH_FILE_BYTES = 1024 * 1024
"""A launch line longer than this is not a launch line."""


@dataclass(frozen=True)
class Problem:
    """One thing wrong with a ``pair add`` request.

    Attributes:
        code: 2 for an input problem, 5 for an archived file whose
            on-disk state disagrees with its record.
        input: The argument it concerns (a path, URL or SHA).
        detail: What is wrong, in one line.
    """

    code: int
    input: str
    detail: str

    def to_dict(self) -> dict[str, object]:
        """``{code, input, detail}`` for the envelope."""
        return {"code": self.code, "input": self.input, "detail": self.detail}


class PairingRefusedError(SourceError):
    """``pair add`` refused the request; nothing was written.

    Attributes:
        problems: Every problem found, in the order checked.
    """

    def __init__(self, problems: list[Problem], *, next_steps: list[NextCommand]) -> None:
        """Refuse with every problem found.

        Args:
            problems: The problems, at least one.
            next_steps: Recovery commands for the envelope's ``next``.
        """
        listed = "; ".join(f"{problem.input}: {problem.detail}" for problem in problems)
        super().__init__(
            f"refusing the pairing: {len(problems)} problem(s): {listed}", next_steps=next_steps
        )
        self.problems = list(problems)
        self.exit_code = 5 if any(problem.code == 5 for problem in problems) else 2


@dataclass
class Findings:
    """Problems and recovery steps collected by the checks."""

    problems: list[Problem] = field(default_factory=list)
    next_steps: list[NextCommand] = field(default_factory=list)

    def add(self, code: int, text: str, detail: str) -> None:
        """Record one problem; ``text`` is scrubbed of control characters.

        Callers redact URL userinfo in ``text`` themselves, because a
        blanket redaction would also eat ``URL@SHA`` arguments whole.
        """
        self.problems.append(Problem(code, clean_text(text, single_line=True), detail))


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


def check_files(
    file_args: list[str], model_id: str, book: RecordBook, findings: Findings
) -> list[ResolvedFile]:
    """Resolve every ``--file`` and check it is archived as recorded."""
    if book.get(model_id) is None:
        reason = book.errors.get(model_id, "not an archived model")
        findings.add(2, model_id, f"{reason}; pair a model this archive holds")
        return []
    resolved: list[ResolvedFile] = []
    seen: set[str] = set()
    targets: set[str] = set()
    roles: list[str] = []
    for text in file_args:
        try:
            path, role = split_file_arg(text)
        except ValueError as exc:
            findings.add(2, redact_userinfo(text), str(exc))
            continue
        roles.append(role)
        if path in seen:
            findings.add(2, text, f"{path} is named by more than one --file")
            continue
        seen.add(path)
        try:
            found = resolve_file(text, path, role, model_id, book)
        except ValueError as exc:
            findings.add(2, redact_userinfo(text), str(exc))
            continue
        if found.target in targets:  # the same file through OWNER/REPO/PATH
            findings.add(2, text, f"{found.target} is named by more than one --file")
            continue
        targets.add(found.target)
        resolved.append(found)
        _check_on_disk(found, findings)
    _check_primary(roles, resolved, model_id, findings)
    return resolved


def _check_primary(
    roles: list[str], resolved: list[ResolvedFile], model_id: str, findings: Findings
) -> None:
    count = roles.count("primary")
    if count != 1:
        findings.add(2, "--file", f"exactly one file must have role primary, found {count}")
        return
    for found in resolved:
        if found.role == "primary" and found.model_id != model_id:
            findings.add(
                2,
                found.text,
                f"the primary file must belong to {model_id}, the model the pairing is "
                f"filed under; pair it under {found.model_id} instead",
            )


def _check_on_disk(found: ResolvedFile, findings: Findings) -> None:
    if found.entry.sha256 is None:
        findings.add(2, found.text, "its record holds no SHA-256; run verify on the model first")
        return
    path = found.model_dir / found.path
    try:
        info = path.lstat()
    except FileNotFoundError:
        findings.add(5, found.text, f"the record lists it but {path} is missing")
        return
    except OSError as exc:
        findings.add(5, found.text, f"cannot stat {path}: {exc.strerror or exc}")
        return
    if not stat.S_ISREG(info.st_mode):
        findings.add(5, found.text, f"{path} is not a regular file")
    elif found.entry.size is not None and info.st_size != found.entry.size:
        findings.add(
            5,
            found.text,
            f"{path} is {info.st_size} bytes but its record says {found.entry.size}",
        )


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


def read_launch(launch: str | None, launch_file: Path | None, findings: Findings) -> str | None:
    """The launch line: ``--launch`` verbatim, or ``--launch-file``'s text.

    A launch file's bytes are kept verbatim except one trailing newline.
    """
    if launch is not None and launch_file is not None:
        findings.add(2, "--launch-file", "give --launch or --launch-file, not both")
        return None
    if launch_file is None:
        return launch
    try:
        if launch_file.stat().st_size > MAX_LAUNCH_FILE_BYTES:
            findings.add(2, str(launch_file), f"larger than {MAX_LAUNCH_FILE_BYTES} bytes")
            return None
        text = launch_file.read_bytes().decode("utf-8")
    except OSError as exc:
        findings.add(2, str(launch_file), f"cannot read it: {exc.strerror or exc}")
        return None
    except UnicodeDecodeError:
        findings.add(2, str(launch_file), "not UTF-8 text")
        return None
    return text.removesuffix("\n")
