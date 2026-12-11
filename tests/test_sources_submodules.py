"""``pin_source`` follows submodules into their own repos (spec 0031 criterion 3).

Pinning a commit reads its ``.gitmodules`` and gitlinks, declares and
fetches every submodule repo as its own source, and pins each submodule
commit in its own repo, recursively. Each pin stored in
``sources.json`` holds only its *direct* links as ``commit``
``Reference``\\ s plus an ``unresolved`` list ``{path, url, sha,
reason}``; the full closure is derived, never stored twice (plan
read-back). A link that cannot be followed is listed in the result's
``unfetchable``, the closure is partial (``complete`` False, exit 4 for
an upstream fault; ``test_sources_pin_faults.py`` pins the others),
and every pin already made is kept. A re-pin fetches only what is
missing. Which URLs are unfetchable is pinned in
``test_sources_submodule_links.py``; this file pins the walk.

Upstreams are sibling bare repos reached through relative ``../x.git``
URLs under the test ``file://`` policy; nothing touches the network.

Expected red (test-first): ``llm_preserver.sources.pin`` does not exist
(ModuleNotFoundError naming the planned module).
"""

import logging
from dataclasses import dataclass
from pathlib import Path

import pytest
from git_shapes import Upstream, git, gitmodules, make_upstream, refs_of
from sources_shapes import add_upstream, new_archive, pin, pin_ref, source_dir, sources_json

CLAIM = ".llm-preserver-pull.json"
GHOST = "0123456789abcdef0123456789abcdef01234567"  # a commit no upstream holds
LEGACY_URL = "http://example.test/acme/legacy"  # plain http: never fetched
LEGACY_SHA = "cd" * 20


@pytest.fixture
def archive(tmp_path: Path) -> Path:
    return new_archive(tmp_path)


def with_submodules(upstream: Upstream, links: dict[str, tuple[str, str]]) -> str:
    """Commit a tree whose gitlinks are ``{path: (url, sha)}``; return its SHA."""
    return upstream.commit(
        files={
            "README.md": f"{upstream.repo} with submodules\n".encode(),
            ".gitmodules": gitmodules({path: url for path, (url, _) in links.items()}),
        },
        gitlinks={path: sha for path, (_, sha) in links.items()},
    )


def entry_pins(archive: Path, upstream: Upstream) -> dict[str, dict]:
    """``{sha: stored pin}`` for ``upstream``'s ``sources.json`` entry."""
    (entry,) = [
        e for e in sources_json(archive)["sources"] if e["path"] == f"sources/{upstream.key}.git"
    ]
    return {stored["sha"]: stored for stored in entry["pins"]}


def pinned_set(result: object) -> set[tuple[str, str]]:
    return {(p.url, p.sha) for p in result.pinned}  # type: ignore[attr-defined]


@dataclass
class Partial:
    engine: Upstream
    ggml: Upstream
    e1: str
    g1: str


def partial_closure(archive: Path, tmp_path: Path) -> Partial:
    """engine@e1 links ggml@g1 (fetchable), ggml@GHOST (no such commit), and a plain-http repo."""
    engine = make_upstream(tmp_path, with_history=False)
    ggml = make_upstream(tmp_path, repo="ggml", with_history=False)
    g1 = ggml.commit()
    e1 = with_submodules(
        engine,
        {
            "ggml": ("../ggml.git", g1),
            "vendor/missing": ("../ggml.git", GHOST),
            "legacy": (LEGACY_URL, LEGACY_SHA),
        },
    )
    add_upstream(archive, engine.url)
    return Partial(engine=engine, ggml=ggml, e1=e1, g1=g1)


def test_pin_recurses_and_pins_each_submodule_in_its_own_repo(
    archive: Path, tmp_path: Path
) -> None:
    engine = make_upstream(tmp_path, with_history=False)
    ggml = make_upstream(tmp_path, repo="ggml", with_history=False)
    deep = make_upstream(tmp_path, repo="deep", with_history=False)
    d1 = deep.commit()
    g1 = with_submodules(ggml, {"third_party/deep": ("../deep.git", d1)})
    e1 = with_submodules(engine, {"ggml": ("../ggml.git", g1)})
    add_upstream(archive, engine.url)

    result = pin(archive, engine.url, e1)

    assert (result.complete, result.exit_code) == (True, 0), result.unfetchable  # type: ignore[attr-defined]
    assert pinned_set(result) == {(engine.url, e1), (ggml.url, g1), (deep.url, d1)}
    for upstream, sha in ((engine, e1), (ggml, g1), (deep, d1)):
        assert refs_of(source_dir(archive, upstream))[pin_ref(sha)] == sha
    declared = {entry["url"] for entry in sources_json(archive)["sources"]}
    assert declared == {engine.url, ggml.url, deep.url}
    # Only direct links are stored; deep is reached through ggml's pin.
    assert [ref["target"] for ref in entry_pins(archive, engine)[e1]["submodules"]] == [ggml.url]
    assert [ref["target"] for ref in entry_pins(archive, ggml)[g1]["submodules"]] == [deep.url]


def test_a_partial_closure_exits_four_lists_what_failed_and_keeps_its_pins(
    archive: Path, tmp_path: Path
) -> None:
    shape = partial_closure(archive, tmp_path)

    result = pin(archive, shape.engine.url, shape.e1)

    assert (result.complete, result.exit_code) == (False, 4)  # type: ignore[attr-defined]
    assert pinned_set(result) == {(shape.engine.url, shape.e1), (shape.ggml.url, shape.g1)}
    failed = {link.path: link for link in result.unfetchable}  # type: ignore[attr-defined]
    assert set(failed) == {"vendor/missing", "legacy"}
    assert (failed["vendor/missing"].url, failed["vendor/missing"].sha) == (shape.ggml.url, GHOST)
    assert (failed["legacy"].url, failed["legacy"].sha) == (LEGACY_URL, LEGACY_SHA)
    assert all(link.reason for link in failed.values())
    assert refs_of(source_dir(archive, shape.engine))[pin_ref(shape.e1)] == shape.e1
    assert refs_of(source_dir(archive, shape.ggml))[pin_ref(shape.g1)] == shape.g1


def test_the_stored_pin_holds_direct_links_as_commit_references_and_the_unresolved(
    archive: Path, tmp_path: Path
) -> None:
    shape = partial_closure(archive, tmp_path)

    pin(archive, shape.engine.url, shape.e1)

    stored = entry_pins(archive, shape.engine)[shape.e1]
    (reference,) = stored["submodules"]
    assert (reference["kind"], reference["target"], reference["pin"]) == (
        "commit",
        shape.ggml.url,
        shape.g1,
    )
    assert reference["ref_version"] == 1
    assert reference["target_schema_version"] == sources_json(archive)["schema_version"]
    unresolved = {link["path"]: link for link in stored["unresolved"]}
    assert set(unresolved) == {"vendor/missing", "legacy"}
    assert (unresolved["legacy"]["url"], unresolved["legacy"]["sha"]) == (LEGACY_URL, LEGACY_SHA)
    assert unresolved["vendor/missing"]["sha"] == GHOST
    assert all(link["reason"] for link in unresolved.values())
    assert set(entry_pins(archive, shape.ggml)) == {shape.g1}


def test_an_unfetchable_submodule_is_never_declared_or_fetched(
    archive: Path, tmp_path: Path
) -> None:
    shape = partial_closure(archive, tmp_path)

    pin(archive, shape.engine.url, shape.e1)

    declared = {entry["url"] for entry in sources_json(archive)["sources"]}
    assert declared == {shape.engine.url, shape.ggml.url}
    assert not (archive / "sources" / "example.test" / "acme" / "legacy.git").exists()


def test_a_gitlink_naming_an_annotated_tag_object_is_not_pinned(
    archive: Path, tmp_path: Path
) -> None:
    # A gitlink is untrusted upstream data: one naming a tag object must
    # not leave a pin ref on that tag object, recorded as a commit.
    engine = make_upstream(tmp_path, with_history=False)
    ggml = make_upstream(tmp_path, repo="ggml")
    g1 = ggml.tip("main")
    assert g1 is not None
    tag_object = ggml.tag("g1-annotated", g1, annotated=True)
    e1 = with_submodules(engine, {"ggml": ("../ggml.git", tag_object)})
    add_upstream(archive, engine.url)

    result = pin(archive, engine.url, e1)

    assert (result.complete, result.exit_code) == (False, 4)  # type: ignore[attr-defined]
    (failed,) = result.unfetchable  # type: ignore[attr-defined]
    assert (failed.path, failed.sha) == ("ggml", tag_object)
    assert g1 in failed.reason
    ggml_refs = refs_of(source_dir(archive, ggml))
    assert pin_ref(tag_object) not in ggml_refs
    stored = entry_pins(archive, engine)[e1]
    assert stored["submodules"] == []
    assert [link["sha"] for link in stored["unresolved"]] == [tag_object]
    assert git("--git-dir", str(source_dir(archive, ggml)), "cat-file", "-t", tag_object) == "tag"


def test_a_re_pin_fetches_only_what_is_missing_and_completes(archive: Path, tmp_path: Path) -> None:
    engine = make_upstream(tmp_path, with_history=False)
    ggml = make_upstream(tmp_path, repo="ggml", with_history=False)
    g1 = ggml.commit()
    e1 = with_submodules(engine, {"ggml": ("../ggml.git", g1)})
    add_upstream(archive, engine.url)
    hidden = tmp_path / "ggml-offline.git"
    ggml.bare.rename(hidden)  # the submodule upstream is unreachable for now
    first = pin(archive, engine.url, e1)
    assert (first.complete, first.exit_code) == (False, 4)  # type: ignore[attr-defined]
    assert [link.path for link in first.unfetchable] == ["ggml"]  # type: ignore[attr-defined]
    hidden.rename(ggml.bare)
    engine.bare.rename(tmp_path / "engine-gone.git")  # a fetch of the parent would now fail

    second = pin(archive, engine.url, e1)

    assert (second.complete, second.exit_code) == (True, 0), second.unfetchable  # type: ignore[attr-defined]
    created = {(p.url, p.sha): p.created for p in second.pinned}  # type: ignore[attr-defined]
    assert created == {(engine.url, e1): False, (ggml.url, g1): True}
    stored = entry_pins(archive, engine)
    assert set(stored) == {e1}
    assert [ref["target"] for ref in stored[e1]["submodules"]] == [ggml.url]
    assert stored[e1]["unresolved"] == []


def test_a_cycle_between_two_repos_claims_each_repo_once(
    archive: Path, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    # alpha@a1 -> beta@b1 -> alpha@a0. pull_claim reads a marker holding
    # this process's own pid as a leftover and clears it (logging
    # "cleared a stale ..."), so re-claiming alpha mid-walk would delete
    # the live claim (plan risk "Same-process re-claim").
    alpha = make_upstream(tmp_path, repo="alpha", with_history=False)
    beta = make_upstream(tmp_path, repo="beta", with_history=False)
    a0 = alpha.commit()
    b1 = with_submodules(beta, {"alpha": ("../alpha.git", a0)})
    a1 = with_submodules(alpha, {"beta": ("../beta.git", b1)})
    add_upstream(archive, alpha.url)

    with caplog.at_level(logging.INFO, logger="llm_preserver"):
        result = pin(archive, alpha.url, a1)

    assert (result.complete, result.exit_code) == (True, 0), result.unfetchable  # type: ignore[attr-defined]
    assert pinned_set(result) == {(alpha.url, a1), (beta.url, b1), (alpha.url, a0)}
    assert not [r for r in caplog.records if "cleared a stale" in r.getMessage()]
    alpha_refs = refs_of(source_dir(archive, alpha))
    assert (alpha_refs[pin_ref(a1)], alpha_refs[pin_ref(a0)]) == (a1, a0)
    assert refs_of(source_dir(archive, beta))[pin_ref(b1)] == b1
    for upstream in (alpha, beta):
        assert not (source_dir(archive, upstream) / CLAIM).exists()
