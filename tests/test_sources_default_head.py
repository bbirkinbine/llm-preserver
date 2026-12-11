"""An archived source's ``HEAD`` names the upstream's default branch.

Found in live use (2026-12-10): ``git init --bare`` under the tool's
isolated config writes ``HEAD -> refs/heads/master``, so plain ``git
log`` inside an archived repo whose upstream default is ``main`` failed
with "your current branch 'master' does not have any commits yet".
``add``, ``sync``, and the pin walk all fetch through ``fetch_repo``;
after a fetch the repo's ``HEAD`` follows the upstream's, when that
branch arrived. Anything else (no symref, a branch that did not arrive,
a symref outside ``refs/heads/``) leaves ``HEAD`` as it was.
"""

from pathlib import Path

import pytest
from git_shapes import git, make_upstream
from sources_shapes import add_upstream, new_archive, source_dir, sync


@pytest.fixture
def archive(tmp_path: Path) -> Path:
    return new_archive(tmp_path)


def head_of(repo: Path) -> str:
    """The ref ``HEAD`` points at, read from the file git writes."""
    return (repo / "HEAD").read_text(encoding="utf-8").strip()


def test_add_points_head_at_the_upstream_default_branch(archive: Path, tmp_path: Path) -> None:
    upstream = make_upstream(tmp_path)

    add_upstream(archive, upstream.url)

    local = source_dir(archive, upstream)
    assert head_of(local) == "ref: refs/heads/main"
    # The user-facing symptom: plain `git log` works in the archived repo.
    assert git("--git-dir", str(local), "log", "--oneline", "-1").strip()


def test_a_non_main_default_branch_is_followed(archive: Path, tmp_path: Path) -> None:
    upstream = make_upstream(tmp_path)
    upstream.branch("develop", upstream.tip("main") or "")
    git("--git-dir", str(upstream.bare), "symbolic-ref", "HEAD", "refs/heads/develop")

    add_upstream(archive, upstream.url)

    assert head_of(source_dir(archive, upstream)) == "ref: refs/heads/develop"


def test_sync_follows_a_changed_upstream_default(archive: Path, tmp_path: Path) -> None:
    upstream = make_upstream(tmp_path)
    add_upstream(archive, upstream.url)
    upstream.branch("trunk", upstream.tip("main") or "")
    git("--git-dir", str(upstream.bare), "symbolic-ref", "HEAD", "refs/heads/trunk")

    sync(archive)

    assert head_of(source_dir(archive, upstream)) == "ref: refs/heads/trunk"


def test_sync_repairs_a_repo_added_before_the_fix(archive: Path, tmp_path: Path) -> None:
    upstream = make_upstream(tmp_path)
    add_upstream(archive, upstream.url)
    local = source_dir(archive, upstream)
    git("--git-dir", str(local), "symbolic-ref", "HEAD", "refs/heads/master")

    sync(archive)

    assert head_of(local) == "ref: refs/heads/main"


def test_a_default_branch_that_did_not_arrive_leaves_head_alone(
    archive: Path, tmp_path: Path
) -> None:
    upstream = make_upstream(tmp_path)
    add_upstream(archive, upstream.url)
    local = source_dir(archive, upstream)
    before = head_of(local)
    # Upstream HEAD names a branch with no commits (an unborn branch).
    git("--git-dir", str(upstream.bare), "symbolic-ref", "HEAD", "refs/heads/unborn")

    sync(archive)

    assert head_of(local) == before


@pytest.mark.parametrize(
    ("stdout", "expected"),
    [
        ("ref: refs/heads/main\tHEAD\nabc\tHEAD\n", "refs/heads/main"),
        ("ref: refs/heads/release/2.x\tHEAD\n", "refs/heads/release/2.x"),
        ("ref: refs/tags/v1\tHEAD\n", None),
        ("ref: refs/heads/main\tHEADX\n", None),
        ("ref: refs/heads/../../config\tHEAD\n", None),
        ("ref: refs/heads/-x\tHEAD\n", None),
        ("ref: refs/heads/a b\tHEAD\n", None),
        ("ref: refs/heads/a\x1bb\tHEAD\n", None),
        ("ref: refs/heads/x.lock\tHEAD\n", None),
        ("ref: refs/heads/a@{1}\tHEAD\n", None),
        ("ref: refs/heads/\tHEAD\n", None),
        ("abc123\tHEAD\n", None),
        ("", None),
    ],
)
def test_only_a_plain_branch_symref_is_accepted(stdout: str, expected: str | None) -> None:
    # The symref text comes from the upstream server, which is untrusted.
    from llm_preserver.sources.default_head import _symref_target

    assert _symref_target(stdout) == expected


def test_a_failed_head_lookup_never_fails_the_add(
    archive: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The fetch already succeeded; HEAD is a convenience. A timeout on the
    # follow-up ls-remote must not leave an undeclared repo behind.
    from sources_shapes import sources_json

    from llm_preserver.sources import refs
    from llm_preserver.sources.errors import SourceEnvError

    upstream = make_upstream(tmp_path)
    real = refs.run_network_git

    def flaky(args: list[str], **kwargs: object) -> object:
        if "--symref" in args:
            raise SourceEnvError("git timed out")
        return real(args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(refs, "run_network_git", flaky)

    add_upstream(archive, upstream.url)

    assert sources_json(archive)["sources"], "the repo must still be declared"
