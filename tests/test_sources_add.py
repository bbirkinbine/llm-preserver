"""``add_source``: declare a repo and fetch it bare (spec 0031 1, 6, 9, 9a).

API pinned here: ``add_source(root, url, *, policy, plan=False)``
returns a result with the envelope's ``data`` fields as attributes —
``url``, ``path`` (absolute), ``changed``, ``plan`` — and raises
``SourceError`` (with ``exit_code``) on a refusal.

Upstreams are local bare repos reached through the test ``file://``
policy (``git_shapes``); nothing here touches the network. Deleting the
upstream is how a test proves a code path made no fetch: any fetch
would fail.

Expected red (test-first): ``llm_preserver.sources`` does not exist
(ModuleNotFoundError naming the planned package).
"""

import shutil
from pathlib import Path

import pytest
from git_shapes import config_value, git, make_upstream, refs_of
from sources_shapes import (
    add_upstream,
    is_iso_utc,
    new_archive,
    read_marker,
    source_dir,
    sources_json,
)

CLAIM = ".llm-preserver-pull.json"


@pytest.fixture
def archive(tmp_path: Path) -> Path:
    return new_archive(tmp_path)


def test_add_fetches_a_bare_repo_at_its_layout_path(archive: Path, tmp_path: Path) -> None:
    upstream = make_upstream(tmp_path)

    result = add_upstream(archive, upstream.url)

    repo = source_dir(archive, upstream)
    assert git("--git-dir", str(repo), "rev-parse", "--is-bare-repository") == "true"
    assert Path(result.path).resolve() == repo.resolve()  # type: ignore[attr-defined]
    assert Path(result.path).is_absolute()  # type: ignore[attr-defined]
    assert result.url == upstream.url  # type: ignore[attr-defined]
    assert result.changed is True  # type: ignore[attr-defined]
    assert result.plan is False  # type: ignore[attr-defined]


def test_add_carries_every_branch_and_tag(archive: Path, tmp_path: Path) -> None:
    upstream = make_upstream(tmp_path)

    add_upstream(archive, upstream.url)

    # main, feature, a lightweight and an annotated tag: all of them,
    # at the same object ids.
    assert refs_of(source_dir(archive, upstream)) == refs_of(upstream.bare)


def test_the_bare_repo_never_collects_garbage_or_prunes(archive: Path, tmp_path: Path) -> None:
    upstream = make_upstream(tmp_path)

    add_upstream(archive, upstream.url)

    repo = source_dir(archive, upstream)
    assert config_value(repo, "gc.auto") == "0"
    assert config_value(repo, "fetch.prune") == "false"


def test_add_writes_its_entry_with_a_relative_path(archive: Path, tmp_path: Path) -> None:
    upstream = make_upstream(tmp_path)

    add_upstream(archive, upstream.url)

    data = sources_json(archive)
    # Spec 0034 criterion 2: every save writes schema 2, min reader 1.
    assert (data.get("schema_version"), data.get("min_reader_version")) == (2, 1)
    (entry,) = data["sources"]  # type: ignore[misc]
    assert set(entry) >= {"url", "path", "added_at", "last_synced_at", "pins"}
    assert entry["url"] == upstream.url
    # Relative to the archive root, so a moved mount still resolves.
    assert entry["path"] == f"sources/{upstream.key}.git"
    assert entry["pins"] == []
    assert "last_sync_failure" in entry
    assert entry["last_sync_failure"] is None
    assert is_iso_utc(entry["added_at"])
    assert is_iso_utc(entry["last_synced_at"])  # a successful add is a sync


def test_the_first_add_raises_a_marker_two_archive_to_three(tmp_path: Path) -> None:
    archive = new_archive(tmp_path, {"tool": "llm-preserver", "schema_version": 2})

    add_upstream(archive, make_upstream(tmp_path).url)

    marker = read_marker(archive)
    assert (marker["schema_version"], marker["min_reader_version"]) == (3, 2)


def test_add_releases_its_repo_claim(archive: Path, tmp_path: Path) -> None:
    upstream = make_upstream(tmp_path)

    add_upstream(archive, upstream.url)

    assert not (source_dir(archive, upstream) / CLAIM).exists()


def test_re_adding_a_declared_repo_is_a_no_op_with_no_network(
    archive: Path, tmp_path: Path
) -> None:
    upstream = make_upstream(tmp_path)
    add_upstream(archive, upstream.url)
    before = (archive / "sources" / "sources.json").read_bytes()
    shutil.rmtree(upstream.bare)  # any fetch would now fail

    result = add_upstream(archive, upstream.url)

    assert result.changed is False  # type: ignore[attr-defined]
    assert (archive / "sources" / "sources.json").read_bytes() == before


def test_the_dot_git_variant_of_a_declared_url_is_the_same_entry(
    archive: Path, tmp_path: Path
) -> None:
    upstream = make_upstream(tmp_path)
    add_upstream(archive, upstream.url)
    assert upstream.url.endswith(".git")

    result = add_upstream(archive, upstream.url.removesuffix(".git"))

    assert result.changed is False  # type: ignore[attr-defined]
    assert len(sources_json(archive)["sources"]) == 1  # type: ignore[arg-type]


def test_a_url_differing_from_a_declared_one_only_by_case_is_refused(
    archive: Path, tmp_path: Path
) -> None:
    # A case-insensitive filesystem sees one directory for both keys.
    from llm_preserver.sources.errors import SourceError

    upstream = make_upstream(tmp_path)
    add_upstream(archive, upstream.url)
    shouting = upstream.url.replace("/acme/engine.git", "/ACME/Engine.git")

    with pytest.raises(SourceError) as info:
        add_upstream(archive, shouting)

    assert info.value.exit_code == 2  # type: ignore[attr-defined]
    assert len(sources_json(archive)["sources"]) == 1  # type: ignore[arg-type]


def test_an_add_interrupted_before_its_entry_is_retried(archive: Path, tmp_path: Path) -> None:
    # add fetches first and writes the entry last; a run killed between
    # the two leaves a repo with no entry, and the next add finishes it.
    upstream = make_upstream(tmp_path)
    add_upstream(archive, upstream.url)
    (archive / "sources" / "sources.json").write_text(
        '{"schema_version": 1, "sources": []}', encoding="utf-8"
    )

    result = add_upstream(archive, upstream.url)

    assert result.changed is True  # type: ignore[attr-defined]
    assert [e["url"] for e in sources_json(archive)["sources"]] == [upstream.url]  # type: ignore[union-attr]


def test_an_entry_whose_repo_is_gone_is_fetched_again(archive: Path, tmp_path: Path) -> None:
    upstream = make_upstream(tmp_path)
    add_upstream(archive, upstream.url)
    shutil.rmtree(source_dir(archive, upstream))

    result = add_upstream(archive, upstream.url)

    assert result.changed is True  # type: ignore[attr-defined]
    assert refs_of(source_dir(archive, upstream)) == refs_of(upstream.bare)


def test_a_failed_fetch_declares_nothing(archive: Path, tmp_path: Path) -> None:
    from llm_preserver.sources.errors import SourceError

    missing = (tmp_path / "upstreams" / "example.test" / "acme" / "gone.git").as_uri()

    with pytest.raises(SourceError) as info:
        add_upstream(archive, missing)

    # A missing repo is a remote-side fault, not an unreachable host.
    assert info.value.exit_code == 4  # type: ignore[attr-defined]
    sources_file = archive / "sources" / "sources.json"
    assert not sources_file.exists() or sources_json(archive)["sources"] == []


def test_a_plan_writes_nothing_and_needs_no_network(tmp_path: Path) -> None:
    archive = new_archive(tmp_path, {"tool": "llm-preserver", "schema_version": 2})
    never_created = (tmp_path / "upstreams" / "example.test" / "acme" / "engine.git").as_uri()

    result = add_upstream(archive, never_created, plan=True)

    assert result.plan is True  # type: ignore[attr-defined]
    assert result.url == never_created  # type: ignore[attr-defined]
    assert not (archive / "sources").exists()
    # --plan never bumps the marker (criterion 6).
    assert read_marker(archive) == {"tool": "llm-preserver", "schema_version": 2}
