"""``verify_sources``: the source half of ``verify`` (spec 0031 criterion 8).

API pinned here, in the planned ``llm_preserver.verify.sources``:
``verify_sources(root, *, quick=False)`` returns a report with
``problems`` (each with ``url``, the declared repo; ``pin``, the pinned
SHA it concerns or None; ``detail``, what failed) and ``undeclared``
(absolute paths of repo directories under ``sources/`` that
``sources.json`` does not declare).

For every declared source the bare repo must pass ``git fsck`` (skipped
by ``quick``) and every pin in ``sources.json`` must have its ref
resolving to that commit (checked by ``quick`` too). A repo whose config
fails the criterion 9 allowlist is a problem named by key, never value.
The CLI wiring (exit 5, ``--repo``, ``--staging``, a sources-only
archive) is pinned in ``test_cli_verify_sources.py``.

Pins are planted with ``record_pin`` (the pass 1 file format plus the
ref), so these tests need no ``pin`` command.

Expected red (test-first): ``llm_preserver.verify.sources`` does not
exist (ModuleNotFoundError naming the planned module).
"""

import shutil
from pathlib import Path

import pytest
from git_shapes import Upstream, git, make_upstream
from sources_shapes import (
    add_upstream,
    corrupt_a_blob,
    new_archive,
    pin_ref,
    record_pin,
    source_dir,
)


@pytest.fixture
def archive(tmp_path: Path) -> Path:
    return new_archive(tmp_path)


def pinned_source(archive: Path, tmp_path: Path) -> tuple[Upstream, str]:
    """A declared upstream with its ``main`` tip pinned."""
    upstream = make_upstream(tmp_path)
    add_upstream(archive, upstream.url)
    sha = upstream.tip("main")
    assert sha is not None
    record_pin(archive, upstream, sha)
    return upstream, sha


def check(archive: Path, *, quick: bool = False) -> object:
    from llm_preserver.verify.sources import verify_sources

    return verify_sources(archive, quick=quick)


def problems_of(report: object) -> list[tuple[str, str | None]]:
    return [(p.url, p.pin) for p in report.problems]  # type: ignore[attr-defined]


def test_an_intact_repo_with_its_pins_has_no_problems(archive: Path, tmp_path: Path) -> None:
    pinned_source(archive, tmp_path)

    report = check(archive)

    assert problems_of(report) == []
    assert list(report.undeclared) == []  # type: ignore[attr-defined]


def test_a_corrupt_object_fails_fsck_naming_the_repo(archive: Path, tmp_path: Path) -> None:
    upstream, _ = pinned_source(archive, tmp_path)
    corrupt_a_blob(source_dir(archive, upstream))

    report = check(archive)

    assert problems_of(report) == [(upstream.url, None)]
    assert report.problems[0].detail.strip()  # type: ignore[attr-defined]


def test_a_pin_whose_ref_is_gone_is_named(archive: Path, tmp_path: Path) -> None:
    upstream, sha = pinned_source(archive, tmp_path)
    git("--git-dir", str(source_dir(archive, upstream)), "update-ref", "-d", pin_ref(sha))

    report = check(archive)

    assert problems_of(report) == [(upstream.url, sha)]


def test_a_pin_whose_ref_names_another_commit_is_named(archive: Path, tmp_path: Path) -> None:
    upstream, sha = pinned_source(archive, tmp_path)
    local = source_dir(archive, upstream)
    other = git("--git-dir", str(local), "rev-parse", "refs/heads/feature")
    assert other != sha
    git("--git-dir", str(local), "update-ref", pin_ref(sha), other)

    report = check(archive)

    assert problems_of(report) == [(upstream.url, sha)]


def test_a_pin_on_a_tag_object_is_named_even_under_quick(archive: Path, tmp_path: Path) -> None:
    # The pin ref must point at a commit object itself, not at an
    # annotated tag that peels to one.
    upstream, _ = pinned_source(archive, tmp_path)
    local = source_dir(archive, upstream)
    tag_object = git("--git-dir", str(local), "rev-parse", "refs/tags/v1-annotated")
    record_pin(archive, upstream, tag_object)

    report = check(archive, quick=True)

    assert problems_of(report) == [(upstream.url, tag_object)]


def test_quick_skips_fsck_but_still_checks_pins(archive: Path, tmp_path: Path) -> None:
    upstream, sha = pinned_source(archive, tmp_path)
    local = source_dir(archive, upstream)
    corrupt_a_blob(local)
    git("--git-dir", str(local), "update-ref", "-d", pin_ref(sha))

    report = check(archive, quick=True)

    assert problems_of(report) == [(upstream.url, sha)]


def test_a_declared_repo_missing_from_disk_is_named(archive: Path, tmp_path: Path) -> None:
    upstream, _ = pinned_source(archive, tmp_path)
    shutil.rmtree(source_dir(archive, upstream))

    report = check(archive)

    assert upstream.url in {url for url, _ in problems_of(report)}


def test_a_repo_config_outside_the_allowlist_is_named_by_key_not_value(
    archive: Path, tmp_path: Path
) -> None:
    upstream, _ = pinned_source(archive, tmp_path)
    config = source_dir(archive, upstream) / "config"
    git("config", "--file", str(config), "url.https://evil.test/.insteadOf", "https://github.com/")

    report = check(archive)

    assert upstream.url in {url for url, _ in problems_of(report)}
    details = " ".join(p.detail for p in report.problems)  # type: ignore[attr-defined]
    assert "insteadof" in details.lower()
    assert "evil.test" not in details


def test_undeclared_repo_directories_are_reported_and_kept(archive: Path, tmp_path: Path) -> None:
    pinned_source(archive, tmp_path)
    stray = archive / "sources" / "other.test" / "someone" / "stray.git"
    stray.mkdir(parents=True)

    report = check(archive)

    assert list(report.undeclared) == [str(stray)]  # type: ignore[attr-defined]
    assert stray.is_dir()
