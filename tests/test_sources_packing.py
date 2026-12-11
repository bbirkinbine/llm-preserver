"""Fetches keep their objects packed (spec 0034 criterion 4).

Every fetch the tool runs (``add``, ``sync``, a pin's submodule fetch)
passes ``-c fetch.unpackLimit=1``, so even a small fetch writes one pack
instead of loose objects. Nothing is written to the repo's own config,
so the repo-config allowlist and existing repos are untouched.

The rule is pinned once at ``fetch_repo``; each entry point gets one
wiring test that the objects its fetch brought in arrived packed (no
new loose objects, one more pack).

Expected red (test-first): a fetch this small is unpacked into loose
objects (git's default ``transfer.unpackLimit`` of 100), a
behavior-level AssertionError on the loose-object count.
"""

from collections.abc import Callable
from pathlib import Path

import pytest
from git_shapes import git, make_upstream, refs_of
from sources_shapes import (
    add_upstream,
    engine_linking_a_missing_commit,
    file_policy,
    new_archive,
    pin,
    source_dir,
    sync,
)


def object_counts(repo: Path) -> dict[str, int]:
    """``git count-objects -v`` as ``{field: value}`` (``count`` is loose objects)."""
    out = git("--git-dir", str(repo), "count-objects", "-v")
    pairs = (line.split(":", 1) for line in out.splitlines() if ":" in line)
    return {name.strip(): int(value) for name, value in pairs}


def test_fetch_repo_writes_one_pack_and_no_loose_objects_or_config(tmp_path: Path) -> None:
    from llm_preserver.sources.add import init_bare_repo
    from llm_preserver.sources.refs import fetch_repo

    upstream = make_upstream(tmp_path)
    repo = tmp_path / "archive-side" / "engine.git"
    init_bare_repo(repo, file_policy())  # type: ignore[arg-type]
    config_before = (repo / "config").read_bytes()

    fetch_repo(repo, upstream.url, file_policy())  # type: ignore[arg-type]

    assert refs_of(repo) == refs_of(upstream.bare)  # precondition: the fetch brought it all
    counts = object_counts(repo)
    assert counts["count"] == 0, counts
    assert counts["packs"] == 1, counts
    assert counts["in-pack"] > 0, counts
    assert (repo / "config").read_bytes() == config_before
    assert "unpacklimit" not in (repo / "config").read_text(encoding="utf-8").lower()


NO_REPO = {"count": 0, "packs": 0, "in-pack": 0}
"""The counts of a repo that does not exist yet."""

Step = Callable[[Path, Path], tuple[Path, dict[str, int]]]
"""Set up, then run one fetching command; return the repo and its counts before."""


def via_add(tmp_path: Path, archive: Path) -> tuple[Path, dict[str, int]]:
    upstream = make_upstream(tmp_path)
    add_upstream(archive, upstream.url)
    return source_dir(archive, upstream), NO_REPO


def via_sync(tmp_path: Path, archive: Path) -> tuple[Path, dict[str, int]]:
    upstream = make_upstream(tmp_path)
    add_upstream(archive, upstream.url)
    upstream.commit()
    repo = source_dir(archive, upstream)
    before = object_counts(repo)
    sync(archive)
    return repo, before


def via_pin_submodule_fetch(tmp_path: Path, archive: Path) -> tuple[Path, dict[str, int]]:
    engine, ggml, engine_sha = engine_linking_a_missing_commit(tmp_path, archive)
    repo = source_dir(archive, ggml)
    before = object_counts(repo)
    pin(archive, engine.url, engine_sha)
    return repo, before


@pytest.mark.parametrize(
    "step",
    [via_add, via_sync, via_pin_submodule_fetch],
    ids=["add", "sync", "pin-submodule-fetch"],
)
def test_each_fetching_command_keeps_what_it_fetched_packed(tmp_path: Path, step: Step) -> None:
    archive = new_archive(tmp_path)

    repo, before = step(tmp_path, archive)

    after = object_counts(repo)
    assert after["count"] == before["count"], (before, after)  # no new loose objects
    assert after["packs"] == before["packs"] + 1, (before, after)
    assert after["in-pack"] > before["in-pack"], (before, after)
