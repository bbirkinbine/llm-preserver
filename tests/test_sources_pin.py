"""``pin_source``: hold an exact commit in its bare repo (spec 0031 criterion 3).

API pinned here: ``pin_source(root, url, sha, *, policy, plan=False)``
returns a result with the envelope's ``data`` fields as attributes —
``url``, ``sha`` (lowercase), ``pinned`` (each with ``url``, ``sha``,
``created``), ``unfetchable`` (each with ``path``, ``url``, ``sha``,
``reason``), ``complete``, ``plan`` — plus ``exit_code`` (0 when the
closure is complete, 4 when it is partial). A refusal before any pin is
made raises ``SourceError`` with ``exit_code`` and ``next_steps``.

A pin is ``refs/llm-preserver/pinned/<sha>`` (Checkpoint 1 amendment
1), outside both fetch refspecs, and is recorded in ``sources.json`` as
a ``SourcePin``. Submodule closure is pinned in
``test_sources_submodules.py``; this file covers one repo.

Deleting the upstream is how a test proves a code path fetched nothing:
any fetch would fail.

Expected red (test-first): ``llm_preserver.sources.pin`` does not exist
(ModuleNotFoundError naming the planned module).
"""

import shutil
from pathlib import Path

import pytest
from git_shapes import Upstream, git, gitmodules, has_commit, make_upstream, refs_of
from sources_shapes import (
    add_upstream,
    new_archive,
    pin,
    pin_ref,
    source_dir,
    sources_json,
    sync,
)

from llm_preserver.sources.errors import SourceError

CLAIM = ".llm-preserver-pull.json"


@pytest.fixture
def archive(tmp_path: Path) -> Path:
    return new_archive(tmp_path)


def declared(archive: Path, tmp_path: Path) -> Upstream:
    """An upstream already added to ``archive`` (pass 1's ``add``)."""
    upstream = make_upstream(tmp_path)
    add_upstream(archive, upstream.url)
    return upstream


def tool_refs(repo: Path) -> dict[str, str]:
    return {ref: oid for ref, oid in refs_of(repo).items() if "llm-preserver" in ref}


def stored_pins(archive: Path, upstream: Upstream) -> list[dict]:
    (entry,) = [
        e for e in sources_json(archive)["sources"] if e["path"] == f"sources/{upstream.key}.git"
    ]
    pins: list[dict] = entry["pins"]
    return pins


def sources_bytes(archive: Path) -> bytes:
    return (archive / "sources" / "sources.json").read_bytes()


def test_pin_creates_the_tool_ref_and_records_the_pin(archive: Path, tmp_path: Path) -> None:
    upstream = declared(archive, tmp_path)
    sha = upstream.tip("main")
    assert sha is not None

    result = pin(archive, upstream.url, sha)

    local = source_dir(archive, upstream)
    assert tool_refs(local) == {pin_ref(sha): sha}
    assert (result.url, result.sha, result.plan) == (upstream.url, sha, False)  # type: ignore[attr-defined]
    assert (result.complete, result.exit_code) == (True, 0)  # type: ignore[attr-defined]
    assert [(p.url, p.sha, p.created) for p in result.pinned] == [(upstream.url, sha, True)]  # type: ignore[attr-defined]
    assert list(result.unfetchable) == []  # type: ignore[attr-defined]
    (stored,) = stored_pins(archive, upstream)
    assert (stored["sha"], stored["submodules"], stored["unresolved"]) == (sha, [], [])
    assert not (local / CLAIM).exists()


def test_a_pinned_commit_survives_an_upstream_force_push(archive: Path, tmp_path: Path) -> None:
    upstream = declared(archive, tmp_path)
    sha = upstream.tip("main")
    assert sha is not None
    pin(archive, upstream.url, sha)
    rewritten = upstream.commit(branch="rewrite", files={"README.md": b"history rewritten\n"})
    upstream.branch("main", rewritten)
    upstream.delete_branch("rewrite")

    sync(archive)

    local = source_dir(archive, upstream)
    assert refs_of(local)["refs/heads/main"] == rewritten
    assert refs_of(local)[pin_ref(sha)] == sha
    assert has_commit(local, sha)


@pytest.mark.parametrize("name", ["abbreviated", "main", "v1"])
def test_anything_but_a_full_sha_is_refused_and_writes_nothing(
    archive: Path, tmp_path: Path, name: str
) -> None:
    upstream = declared(archive, tmp_path)
    tip = upstream.tip("main")
    assert tip is not None
    given = tip[:12] if name == "abbreviated" else name
    before = sources_bytes(archive)

    with pytest.raises(SourceError) as refused:
        pin(archive, upstream.url, given)

    assert refused.value.exit_code == 2
    assert tool_refs(source_dir(archive, upstream)) == {}
    assert sources_bytes(archive) == before


def test_an_unfetched_commit_is_refused_with_sync_in_next(archive: Path, tmp_path: Path) -> None:
    upstream = declared(archive, tmp_path)
    newer = upstream.commit()  # upstream only: no sync has fetched it

    with pytest.raises(SourceError) as refused:
        pin(archive, upstream.url, newer)

    assert refused.value.exit_code == 2
    assert any("sync" in step.argv for step in refused.value.next_steps)
    assert tool_refs(source_dir(archive, upstream)) == {}


def test_a_branch_named_like_the_sha_does_not_stand_in_for_it(
    archive: Path, tmp_path: Path
) -> None:
    # Upstream ref names are untrusted: a branch called <40 hex> must not
    # let a commit the repo does not hold pass as pinned.
    upstream = make_upstream(tmp_path)
    ghost = "ab" * 20
    tip = upstream.tip("main")
    assert tip is not None
    upstream.branch(ghost, tip)
    add_upstream(archive, upstream.url)

    with pytest.raises(SourceError) as refused:
        pin(archive, upstream.url, ghost)

    assert refused.value.exit_code == 2
    assert tool_refs(source_dir(archive, upstream)) == {}


def test_an_annotated_tag_object_id_is_refused_naming_its_commit(
    archive: Path, tmp_path: Path
) -> None:
    # A tag object's id is a full 40-hex SHA too, but criterion 3 refuses
    # tags: pinning it would point a pin ref at a tag object recorded as
    # a commit. The refusal names the commit the tag points to.
    upstream = declared(archive, tmp_path)
    local = source_dir(archive, upstream)
    tag_object = refs_of(local)["refs/tags/v1-annotated"]
    commit = git("--git-dir", str(local), "rev-parse", "refs/tags/v1-annotated^{commit}")
    assert tag_object != commit
    before = sources_bytes(archive)

    with pytest.raises(SourceError) as refused:
        pin(archive, upstream.url, tag_object)

    assert refused.value.exit_code == 2
    assert commit in str(refused.value)
    assert tool_refs(local) == {}
    assert sources_bytes(archive) == before


def test_pin_on_an_undeclared_url_is_refused_with_add_in_next(
    archive: Path, tmp_path: Path
) -> None:
    declared(archive, tmp_path)
    stranger = make_upstream(tmp_path, repo="stranger")
    sha = stranger.tip("main")
    assert sha is not None

    with pytest.raises(SourceError) as refused:
        pin(archive, stranger.url, sha)

    assert refused.value.exit_code == 2
    assert any("sources" in step.argv and "add" in step.argv for step in refused.value.next_steps)
    assert not (archive / "sources" / f"{stranger.key}.git").exists()


def test_an_uppercase_sha_is_accepted_and_stored_lowercase(archive: Path, tmp_path: Path) -> None:
    upstream = declared(archive, tmp_path)
    sha = upstream.tip("main")
    assert sha is not None

    result = pin(archive, upstream.url, sha.upper())

    assert result.sha == sha  # type: ignore[attr-defined]
    assert tool_refs(source_dir(archive, upstream)) == {pin_ref(sha): sha}
    assert [stored["sha"] for stored in stored_pins(archive, upstream)] == [sha]


def test_re_pinning_is_ok_creates_nothing_and_needs_no_network(
    archive: Path, tmp_path: Path
) -> None:
    upstream = declared(archive, tmp_path)
    sha = upstream.tip("main")
    assert sha is not None
    pin(archive, upstream.url, sha)
    shutil.rmtree(upstream.bare)  # any fetch would now fail

    again = pin(archive, upstream.url, sha)

    assert (again.complete, again.exit_code) == (True, 0)  # type: ignore[attr-defined]
    assert [(p.url, p.sha, p.created) for p in again.pinned] == [(upstream.url, sha, False)]  # type: ignore[attr-defined]
    assert [stored["sha"] for stored in stored_pins(archive, upstream)] == [sha]
    assert tool_refs(source_dir(archive, upstream)) == {pin_ref(sha): sha}


def test_a_plan_writes_nothing_and_fetches_no_submodule(archive: Path, tmp_path: Path) -> None:
    engine = make_upstream(tmp_path, with_history=False)
    ggml = make_upstream(tmp_path, repo="ggml", with_history=False)
    g1 = ggml.commit()
    e1 = engine.commit(
        files={"README.md": b"engine\n", ".gitmodules": gitmodules({"ggml": "../ggml.git"})},
        gitlinks={"ggml": g1},
    )
    add_upstream(archive, engine.url)
    before = sources_bytes(archive)

    result = pin(archive, engine.url, e1, plan=True)

    assert result.plan is True  # type: ignore[attr-defined]
    assert (engine.url, e1) in {(p.url, p.sha) for p in result.pinned}  # type: ignore[attr-defined]
    assert tool_refs(source_dir(archive, engine)) == {}
    assert not source_dir(archive, ggml).exists()
    assert sources_bytes(archive) == before
    assert not (source_dir(archive, engine) / CLAIM).exists()
