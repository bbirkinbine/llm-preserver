"""The repo-config allowlist (spec 0031 criterion 9, Checkpoint 1 amendment 2).

Before any git call on an existing bare repo, its ``config`` holds only
keys this tool writes, and ``objects/info/alternates`` does not exist.
Anything else means the repo was altered outside the tool: the command
refuses at exit 5 (integrity), naming the repo and the key, never the
key's value. In ``sync`` a refused repo is that repo's error and the
others still sync.
"""

import json
from pathlib import Path

import pytest
from git_shapes import Upstream, git, make_upstream, refs_of
from sources_shapes import add_upstream, new_archive, source_dir, sources_json, sync

PLANTED = "PLANTED-VALUE-7f3a"
"""Part of every planted value: no refusal may echo it."""


@pytest.fixture
def archive(tmp_path: Path) -> Path:
    return new_archive(tmp_path)


def set_key(repo: Path, key: str, value: str) -> None:
    git("config", "--file", str(repo / "config"), key, value)


def plant_alternate_refs_command(repo: Path, tmp_path: Path, other: Upstream) -> Path:
    """The adversarial reviewer's vector: an alternate plus a command to list its refs."""
    ran = tmp_path / "alternate-refs-command-ran"
    (repo / "objects" / "info").mkdir(parents=True, exist_ok=True)
    (repo / "objects" / "info" / "alternates").write_text(
        f"{other.bare / 'objects'}\n", encoding="utf-8"
    )
    set_key(repo, "core.alternateRefsCommand", f"/usr/bin/touch {ran} #{PLANTED}")
    return ran


PLANTS: dict[str, tuple[str, str]] = {
    "insteadOf": (f"url.https://{PLANTED}.test/.insteadOf", "https://example.test/"),
    "proxy": ("http.proxy", f"http://{PLANTED}.test:3128"),
    "sslVerify": ("http.sslVerify", "false"),
    "include": ("include.path", f"/nonexistent/{PLANTED}"),
}


def assert_refused(error: str | None, key: str) -> None:
    assert error, "expected a refusal"
    assert key.lower() in error.lower()
    assert "PLANTED-VALUE" not in error.upper()


@pytest.mark.parametrize("plant", sorted(PLANTS))
def test_sync_refuses_a_repo_with_a_key_the_tool_never_writes(
    archive: Path, tmp_path: Path, plant: str
) -> None:
    upstream = make_upstream(tmp_path)
    add_upstream(archive, upstream.url)
    local = source_dir(archive, upstream)
    key, value = PLANTS[plant]
    set_key(local, key, value)
    before = refs_of(local)
    upstream.commit()

    result = sync(archive)

    (repo,) = result.repos  # type: ignore[attr-defined]
    assert repo.exit_code == 5  # type: ignore[attr-defined]
    assert result.exit_code == 5  # type: ignore[attr-defined]
    shown_key = key.split(".")[-1] if plant == "insteadOf" else key
    assert_refused(repo.error, shown_key)  # type: ignore[attr-defined]
    assert str(local) in repo.error  # type: ignore[attr-defined]
    assert refs_of(local) == before


def test_an_alternate_refs_command_never_runs(archive: Path, tmp_path: Path) -> None:
    upstream = make_upstream(tmp_path)
    add_upstream(archive, upstream.url)
    local = source_dir(archive, upstream)
    other = make_upstream(tmp_path, repo="alternate")
    ran = plant_alternate_refs_command(local, tmp_path, other)
    upstream.commit()

    for plan in (True, False):
        (repo,) = sync(archive, plan=plan).repos  # type: ignore[attr-defined]
        assert repo.exit_code == 5, repo.error  # type: ignore[attr-defined]
        assert "alternate" in repo.error.lower()  # type: ignore[attr-defined]
        assert PLANTED not in repo.error  # type: ignore[attr-defined]
    assert not ran.exists()


def test_an_alternates_file_alone_is_refused(archive: Path, tmp_path: Path) -> None:
    upstream = make_upstream(tmp_path)
    add_upstream(archive, upstream.url)
    local = source_dir(archive, upstream)
    (local / "objects" / "info").mkdir(parents=True, exist_ok=True)
    (local / "objects" / "info" / "alternates").write_text("/nonexistent\n", encoding="utf-8")

    (repo,) = sync(archive).repos  # type: ignore[attr-defined]

    assert repo.exit_code == 5  # type: ignore[attr-defined]
    assert "objects/info/alternates" in repo.error  # type: ignore[attr-defined]


def test_a_refused_repo_does_not_stop_the_others(archive: Path, tmp_path: Path) -> None:
    tampered = make_upstream(tmp_path)
    healthy = make_upstream(tmp_path, repo="other-engine")
    add_upstream(archive, tampered.url)
    add_upstream(archive, healthy.url)
    set_key(source_dir(archive, tampered), "http.proxy", f"http://{PLANTED}.test")
    new_tip = healthy.commit()

    result = sync(archive)

    by_url = {repo.url: repo for repo in result.repos}  # type: ignore[attr-defined]
    assert by_url[tampered.url].exit_code == 5
    assert by_url[healthy.url].error is None
    assert refs_of(source_dir(archive, healthy))["refs/heads/main"] == new_tip
    assert result.exit_code == 5  # type: ignore[attr-defined]


def test_re_adding_over_a_tampered_repo_is_refused_and_declares_nothing(
    archive: Path, tmp_path: Path
) -> None:
    from llm_preserver.sources.errors import SourceError

    upstream = make_upstream(tmp_path)
    add_upstream(archive, upstream.url)
    sources = archive / "sources" / "sources.json"
    sources.write_text(json.dumps({"schema_version": 1, "sources": []}), encoding="utf-8")
    set_key(source_dir(archive, upstream), "http.sslVerify", "false")

    with pytest.raises(SourceError) as info:
        add_upstream(archive, upstream.url)

    assert info.value.exit_code == 5  # type: ignore[attr-defined]
    assert_refused(str(info.value), "http.sslverify")
    assert sources_json(archive)["sources"] == []


def test_a_freshly_added_repo_passes_the_allowlist(archive: Path, tmp_path: Path) -> None:
    from sources_shapes import file_policy

    from llm_preserver.sources.repo_config import require_tool_config

    upstream = make_upstream(tmp_path)
    add_upstream(archive, upstream.url)

    require_tool_config(source_dir(archive, upstream), file_policy())  # type: ignore[arg-type]

    (repo,) = sync(archive).repos  # type: ignore[attr-defined]
    assert repo.error is None
