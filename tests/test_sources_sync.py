"""``sync_sources``: fetch declared repos, never prune (spec 0031 criterion 2).

API pinned here: ``sync_sources(root, *, policy, urls=None, plan=False)``
returns a result with ``repos`` (each with ``url``, ``path``, ``moved``,
``error``) and ``plan``; each moved ref has ``ref`` (full refname),
``old`` (None for a new ref) and ``new``. A per-repo failure is listed
in that repo's ``error`` and the rest still sync (plan read-back). An
undeclared ``--url`` is refused at exit 2 before anything is fetched.

Expected red (test-first): ``llm_preserver.sources`` does not exist
(ModuleNotFoundError naming the planned package).
"""

import shutil
from pathlib import Path

import pytest
from git_shapes import Upstream, git, has_commit, make_upstream, refs_of
from sources_shapes import add_upstream, new_archive, source_dir, sync


@pytest.fixture
def archive(tmp_path: Path) -> Path:
    return new_archive(tmp_path)


def declared(archive: Path, tmp_path: Path) -> Upstream:
    """An upstream already added to ``archive``.

    Called in each test body, not a fixture: the add goes through the
    planned module, and its absence must fail the test, not its setup.
    """
    upstream = make_upstream(tmp_path)
    add_upstream(archive, upstream.url)
    return upstream


def moves(repo_result: object) -> set[tuple[str, str | None, str]]:
    return {(m.ref, m.old, m.new) for m in repo_result.moved}  # type: ignore[attr-defined]


def only_repo(result: object) -> object:
    (repo,) = result.repos  # type: ignore[attr-defined]
    return repo


def test_sync_reports_each_moved_ref_with_old_and_new(archive: Path, tmp_path: Path) -> None:
    upstream = declared(archive, tmp_path)
    old_main = upstream.tip("main")
    new_main = upstream.commit()
    dev = upstream.commit(branch="dev")
    v2 = upstream.tag("v2", new_main)

    result = sync(archive)

    repo = only_repo(result)
    assert repo.error is None  # type: ignore[attr-defined]
    assert moves(repo) == {
        ("refs/heads/main", old_main, new_main),
        ("refs/heads/dev", None, dev),
        ("refs/tags/v2", None, v2),
    }
    assert result.plan is False  # type: ignore[attr-defined]
    assert refs_of(source_dir(archive, upstream))["refs/heads/main"] == new_main


def test_a_sync_with_nothing_new_moves_nothing(archive: Path, tmp_path: Path) -> None:
    declared(archive, tmp_path)

    repo = only_repo(sync(archive))

    assert repo.error is None  # type: ignore[attr-defined]
    assert moves(repo) == set()


def test_a_branch_deleted_upstream_is_kept(archive: Path, tmp_path: Path) -> None:
    upstream = declared(archive, tmp_path)
    feature = upstream.tip("feature")
    upstream.delete_branch("feature")

    sync(archive)

    assert refs_of(source_dir(archive, upstream))["refs/heads/feature"] == feature


def plant_pin(local: Path, sha: str) -> str:
    """A pin where the tool keeps them: ``refs/llm-preserver/pinned/<sha>``."""
    pin_ref = f"refs/llm-preserver/pinned/{sha}"
    git("--git-dir", str(local), "update-ref", pin_ref, sha)
    return pin_ref


def test_the_fetch_refspecs_are_only_branches_and_tags() -> None:
    # Checkpoint 1 amendment 1: no negative refspec; the tool's refs
    # live outside refs/heads/ and refs/tags/ entirely.
    from llm_preserver.sources import refs

    assert refs.FETCH_REFSPECS == ("+refs/heads/*:refs/heads/*", "+refs/tags/*:refs/tags/*")
    assert refs.TOOL_NAMESPACE == "refs/llm-preserver/"


def test_an_upstream_llm_preserver_tag_is_an_ordinary_tag_and_leaves_the_pin_alone(
    archive: Path, tmp_path: Path
) -> None:
    upstream = declared(archive, tmp_path)
    pinned = upstream.tip("main")
    local = source_dir(archive, upstream)
    pin_ref = plant_pin(local, pinned)
    impostor = upstream.commit(branch="impostor")
    tag = upstream.tag(f"llm-preserver/pinned/{pinned}", impostor)

    repo = only_repo(sync(archive))

    assert repo.error is None  # type: ignore[attr-defined]
    assert refs_of(local)[pin_ref] == pinned
    # The upstream tag arrives like any other tag, nowhere near the pin.
    assert refs_of(local)[f"refs/tags/llm-preserver/pinned/{pinned}"] == tag
    assert pin_ref not in {ref for ref, _, _ in moves(repo)}


@pytest.mark.parametrize("tag_name", ["LLM-Preserver/pinned/{sha}", "llm-preserver"])
def test_upstream_tags_that_look_like_the_tool_namespace_never_touch_a_pin(
    archive: Path, tmp_path: Path, tag_name: str
) -> None:
    upstream = declared(archive, tmp_path)
    pinned = upstream.tip("main")
    local = source_dir(archive, upstream)
    pin_ref = plant_pin(local, pinned)
    impostor = upstream.commit(branch="impostor")
    upstream.tag(tag_name.format(sha=pinned), impostor)

    repo = only_repo(sync(archive))

    assert repo.error is None, repo.error  # type: ignore[attr-defined]
    assert refs_of(local)[pin_ref] == pinned
    assert pin_ref not in {ref for ref, _, _ in moves(repo)}


def test_url_filter_syncs_only_the_named_repo(archive: Path, tmp_path: Path) -> None:
    first = make_upstream(tmp_path)
    second = make_upstream(tmp_path, repo="other-engine")
    add_upstream(archive, first.url)
    add_upstream(archive, second.url)
    second_before = refs_of(source_dir(archive, second))
    first.commit()
    second.commit()

    # Matched by layout key, so the .git-less spelling names the same repo.
    result = sync(archive, urls=[first.url.removesuffix(".git")])

    assert [repo.url for repo in result.repos] == [first.url]  # type: ignore[attr-defined]
    assert refs_of(source_dir(archive, first)) == refs_of(first.bare)
    assert refs_of(source_dir(archive, second)) == second_before


def test_an_undeclared_url_is_refused_before_anything_is_fetched(
    archive: Path, tmp_path: Path
) -> None:
    from llm_preserver.sources.errors import SourceError

    upstream = declared(archive, tmp_path)

    before = refs_of(source_dir(archive, upstream))
    upstream.commit()
    stranger = make_upstream(tmp_path, repo="stranger")

    with pytest.raises(SourceError) as info:
        sync(archive, urls=[upstream.url, stranger.url])

    assert info.value.exit_code == 2  # type: ignore[attr-defined]
    assert refs_of(source_dir(archive, upstream)) == before


def test_a_plan_lists_the_moves_and_writes_nothing(archive: Path, tmp_path: Path) -> None:
    upstream = declared(archive, tmp_path)
    old_main = upstream.tip("main")
    new_main = upstream.commit()
    local = source_dir(archive, upstream)
    refs_before = refs_of(local)
    sources_before = (archive / "sources" / "sources.json").read_bytes()

    result = sync(archive, plan=True)

    assert result.plan is True  # type: ignore[attr-defined]
    assert ("refs/heads/main", old_main, new_main) in moves(only_repo(result))
    assert refs_of(local) == refs_before
    assert not has_commit(local, new_main)  # ls-remote fetched no objects
    assert (archive / "sources" / "sources.json").read_bytes() == sources_before
    assert not (local / ".llm-preserver-pull.json").exists()


def test_a_failing_repo_is_listed_and_the_others_still_sync(archive: Path, tmp_path: Path) -> None:
    broken = make_upstream(tmp_path)
    healthy = make_upstream(tmp_path, repo="other-engine")
    add_upstream(archive, broken.url)
    add_upstream(archive, healthy.url)
    shutil.rmtree(broken.bare)
    new_tip = healthy.commit()

    result = sync(archive)

    by_url = {repo.url: repo for repo in result.repos}  # type: ignore[attr-defined]
    assert by_url[broken.url].error  # a non-empty reason
    # The run exits with the failing repo's code: a vanished upstream is 4.
    assert result.exit_code == by_url[broken.url].exit_code == 4  # type: ignore[attr-defined]
    assert by_url[healthy.url].error is None
    assert refs_of(source_dir(archive, healthy))["refs/heads/main"] == new_tip
