"""A failed ``sources sync`` is recorded on its entry (spec 0034 criterion 1).

When a real sync (not ``--plan``) fails for a declared repo whose entry
passed its layout-path, URL-match and real-directory checks, the entry
gets ``last_sync_failure: {at, error, exit_code}``: a fetch error or
timeout, a stall, the repo-config check, or a missing
bare repo. ``error`` is the repo's error as the envelope reports it,
userinfo redacted, every whitespace run (U+2028/U+2029 included)
collapsed to one space, cut to 500 characters ending in ``...`` when
cut. A later successful sync, an ``add`` that re-fetches the repo, or a
pin's successful submodule fetch of it clears the field. The run's exit
code and envelope are unchanged; a failure that cannot be written (the
``sources.json`` claim stays held) keeps the failure's exit code and is
reported as ``stamp_error``.

A hand-edited entry (refused at exit 1 before any fetch) and a
``--plan`` run record nothing.

Expected red (test-first): ``sync`` records no failure (the entry has no
``last_sync_failure``: KeyError / behavior-level AssertionError).
"""

import shutil
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

import pytest
from git_shapes import Upstream, git, make_upstream
from pull_claim_shapes import OTHER_USER_PID, holder, install_kill, pin_host, plant
from sources_shapes import (
    add_upstream,
    engine_linking_a_missing_commit,
    is_iso_utc,
    new_archive,
    pin,
    source_dir,
    sources_json,
    sync,
)

CLAIM = ".llm-preserver-pull.json"
TIMEOUT = "git timed out after 86400 seconds and was stopped; check the network and re-run"


@pytest.fixture
def archive(tmp_path: Path) -> Path:
    return new_archive(tmp_path)


def entry_of(archive: Path, upstream: Upstream) -> dict:
    (entry,) = [
        e for e in sources_json(archive)["sources"] if e["path"] == f"sources/{upstream.key}.git"
    ]
    found: dict = entry
    return found


def failure_of(archive: Path, upstream: Upstream) -> object:
    """The entry's ``last_sync_failure``; the field is always written (None when clear)."""
    entry = entry_of(archive, upstream)
    assert "last_sync_failure" in entry, entry
    return entry["last_sync_failure"]


def only_repo(result: object) -> object:
    (repo,) = result.repos  # type: ignore[attr-defined]
    return repo


def now() -> datetime:
    return datetime.now(UTC).replace(microsecond=0)


def remove_upstream(archive: Path, upstream: Upstream, tmp_path: Path, mp: object) -> None:
    shutil.rmtree(upstream.bare)


def remove_bare_repo(archive: Path, upstream: Upstream, tmp_path: Path, mp: object) -> None:
    shutil.rmtree(source_dir(archive, upstream))


def alter_repo_config(archive: Path, upstream: Upstream, tmp_path: Path, mp: object) -> None:
    git("config", "--file", str(source_dir(archive, upstream) / "config"), "http.proxy", "x")


def hold_repo_claim(archive: Path, upstream: Upstream, tmp_path: Path, mp: object) -> None:
    pin_host(mp)  # type: ignore[arg-type]
    install_kill(mp)  # type: ignore[arg-type]
    marker = source_dir(archive, upstream) / CLAIM
    plant(marker, holder(tmp_path, pid=OTHER_USER_PID, repo_id=upstream.url))


def time_out_the_fetch(archive: Path, upstream: Upstream, tmp_path: Path, mp: object) -> None:
    from llm_preserver.sources.errors import SourceEnvError

    def stalled(*args: object, **kwargs: object) -> None:
        raise SourceEnvError(TIMEOUT)

    mp.setattr("llm_preserver.sources.sync.fetch_repo", stalled)  # type: ignore[attr-defined]


Fault = Callable[[Path, Upstream, Path, pytest.MonkeyPatch], None]
FAULTS: dict[str, tuple[Fault, int]] = {
    "upstream-removed": (remove_upstream, 4),
    "bare-repo-missing": (remove_bare_repo, 1),
    "repo-config-check": (alter_repo_config, 5),
    "timeout": (time_out_the_fetch, 3),
}


@pytest.mark.parametrize("fault", sorted(FAULTS))
def test_a_failed_sync_records_when_why_and_the_exit_code_on_the_entry(
    archive: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fault: str
) -> None:
    upstream = make_upstream(tmp_path)
    add_upstream(archive, upstream.url)
    upstream.commit()
    synced_before = entry_of(archive, upstream)["last_synced_at"]
    make_fault, code = FAULTS[fault]
    make_fault(archive, upstream, tmp_path, monkeypatch)
    started = now()

    result = sync(archive)

    repo = only_repo(result)
    # The run itself is unchanged: same exit code, same per-repo error.
    assert result.exit_code == repo.exit_code == code, repo.error  # type: ignore[attr-defined]
    shown: str = repo.error  # type: ignore[attr-defined]
    assert shown
    failure = failure_of(archive, upstream)
    assert isinstance(failure, dict), failure
    assert set(failure) == {"at", "error", "exit_code"}
    assert failure["exit_code"] == code
    if len(shown) <= 500:
        assert failure["error"] == shown
    else:  # a long temp path; the cut itself is pinned below
        assert failure["error"].startswith(shown[:450])
        assert len(failure["error"]) <= 500
    assert is_iso_utc(failure["at"])
    assert started <= datetime.fromisoformat(failure["at"]) <= now()
    assert entry_of(archive, upstream)["last_synced_at"] == synced_before  # not a sync


def test_the_recorded_error_is_one_redacted_line_cut_to_500_characters(
    archive: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from llm_preserver.sources.errors import SourceFetchError

    upstream = make_upstream(tmp_path)
    add_upstream(archive, upstream.url)
    raw = (
        "fetching https://alice:s3cret@github.com/acme/engine failed:\n"
        "first line\u2028second  line\u2029third\tline\r\nfourth " + "x" * 1000
    )

    def failing(*args: object, **kwargs: object) -> None:
        raise SourceFetchError(raw)

    monkeypatch.setattr("llm_preserver.sources.sync.fetch_repo", failing)

    result = sync(archive)

    assert result.exit_code == 4  # type: ignore[attr-defined]
    failure = failure_of(archive, upstream)
    assert isinstance(failure, dict), failure
    error = failure["error"]
    for broken in ("\n", "\r", "\t", "\u2028", "\u2029", "  "):
        assert broken not in error, (broken, error)
    assert "s3cret" not in error
    assert "alice" not in error
    assert "first line second line third line" in error
    assert error.endswith("...")
    assert len(error) == 500


@pytest.mark.parametrize("case", ["hand-edited-entry", "plan"])
def test_a_tampered_entry_or_a_plan_records_nothing(
    archive: Path, tmp_path: Path, case: str
) -> None:
    upstream = make_upstream(tmp_path)
    add_upstream(archive, upstream.url)
    if case == "hand-edited-entry":
        # The entry's URL names another repo: refused at exit 1, before any fetch.
        other = make_upstream(tmp_path, repo="other-engine").url
        path = archive / "sources" / "sources.json"
        path.write_text(path.read_text(encoding="utf-8").replace(upstream.url, other))
    else:
        shutil.rmtree(upstream.bare)
    before = (archive / "sources" / "sources.json").read_bytes()

    result = sync(archive, plan=case == "plan")

    assert only_repo(result).error  # type: ignore[attr-defined]
    assert (archive / "sources" / "sources.json").read_bytes() == before


def failed_once(archive: Path, upstream: Upstream, tmp_path: Path) -> Path:
    """Sync ``upstream`` while it is moved away; return where it went."""
    away = tmp_path / "moved-away.git"
    upstream.bare.rename(away)
    sync(archive, urls=[upstream.url])
    assert failure_of(archive, upstream), "precondition: a recorded failure"
    return away


def test_a_later_successful_sync_clears_the_failure(archive: Path, tmp_path: Path) -> None:
    upstream = make_upstream(tmp_path)
    add_upstream(archive, upstream.url)
    failed_once(archive, upstream, tmp_path).rename(upstream.bare)
    started = now()

    result = sync(archive)

    assert result.exit_code == 0  # type: ignore[attr-defined]
    assert failure_of(archive, upstream) is None
    assert datetime.fromisoformat(entry_of(archive, upstream)["last_synced_at"]) >= started


def test_an_add_that_re_fetches_a_missing_bare_repo_clears_the_failure(
    archive: Path, tmp_path: Path
) -> None:
    upstream = make_upstream(tmp_path)
    add_upstream(archive, upstream.url)
    shutil.rmtree(source_dir(archive, upstream))
    sync(archive)
    assert failure_of(archive, upstream), "precondition: a recorded failure"

    add_upstream(archive, upstream.url)

    assert failure_of(archive, upstream) is None


def test_a_pins_successful_submodule_fetch_clears_that_repos_failure(
    archive: Path, tmp_path: Path
) -> None:
    engine, ggml, engine_sha = engine_linking_a_missing_commit(tmp_path, archive)
    failed_once(archive, ggml, tmp_path).rename(ggml.bare)

    result = pin(archive, engine.url, engine_sha)

    assert result.complete is True  # type: ignore[attr-defined]
    assert failure_of(archive, ggml) is None


def test_a_failure_that_cannot_be_written_keeps_its_exit_code_and_is_a_record_error(
    archive: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from llm_preserver.sources import store

    upstream = make_upstream(tmp_path)
    add_upstream(archive, upstream.url)
    shutil.rmtree(upstream.bare)
    before = (archive / "sources" / "sources.json").read_bytes()
    pin_host(monkeypatch)
    install_kill(monkeypatch)
    plant(archive / "sources" / CLAIM, holder(tmp_path, pid=OTHER_USER_PID))
    monkeypatch.setattr(store, "claim_sleep", lambda seconds: None)

    result = sync(archive)

    repo = only_repo(result)
    assert repo.error  # type: ignore[attr-defined]
    assert result.exit_code == repo.exit_code == 4  # type: ignore[attr-defined]
    assert repo.record_error  # type: ignore[attr-defined]
    assert repo.to_dict()["record_error"] == repo.record_error  # type: ignore[attr-defined]
    # stamp_error keeps its one meaning: a successful fetch's time unsaved.
    assert repo.stamp_error is None  # type: ignore[attr-defined]
    assert (archive / "sources" / "sources.json").read_bytes() == before


def test_a_repo_held_by_another_run_is_not_recorded_as_a_sync_failure(
    archive: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A held claim says nothing about the upstream (spec 0034 review decision).

    Recording it raced a concurrent run's success: the holder stamps
    ``last_synced_at``, then this run writes a "failure" a moment later
    and ``status`` reads ``sync failed`` on a freshly synced repo.
    """
    upstream = make_upstream(tmp_path)
    add_upstream(archive, upstream.url)
    upstream.commit()
    hold_repo_claim(archive, upstream, tmp_path, monkeypatch)
    before = (archive / "sources" / "sources.json").read_bytes()

    result = sync(archive)

    repo = only_repo(result)
    assert repo.error  # type: ignore[attr-defined]
    assert result.exit_code == 3  # type: ignore[attr-defined]
    assert repo.record_error is None  # type: ignore[attr-defined]
    assert failure_of(archive, upstream) is None
    assert (archive / "sources" / "sources.json").read_bytes() == before
