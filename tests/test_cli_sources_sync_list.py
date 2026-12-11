"""CLI wiring for ``sources sync`` and ``sources list`` (spec 0031 2, 4, 5).

Split from ``test_cli_sources.py`` (300-line rule), which documents the
contract and the ``URL_POLICY`` seam. The rules (moves, no-prune, the
``--url`` filter, offline listing) are pinned in ``test_sources_sync.py``
and ``test_sources_list.py``; these tests check only that the commands
emit them through the ADR 0005 envelope and agree with their human text.

Spec 0034 criteria 1 and 3: ``sources list`` text appends ``  sync
failed: <at>`` to a source's dates when its recorded failure is newer
than its last success, and ``--json`` carries ``last_sync_failure``
(or null) whenever it is set; ``sync`` text says when a failure could
not be recorded.

Expected red (test-first): no ``sources`` command group and no
``llm_preserver.cli.sources_cmd`` module yet; for spec 0034, no
``last_sync_failure`` in the listing and no
``llm_preserver.sources.sync_record`` module.
"""

import json
import shutil
from collections.abc import Callable
from pathlib import Path

import click
import pytest
from git_shapes import Upstream, make_upstream
from sources_shapes import (
    add_upstream,
    file_policy,
    is_iso_utc,
    new_archive,
    plant_sync_failure,
    source_dir,
)
from typer.testing import CliRunner, Result

from llm_preserver.cli import app

runner = CliRunner()


@pytest.fixture
def cli(monkeypatch: pytest.MonkeyPatch) -> Callable[..., Result]:
    """``llm-preserver sources <argv>``, seam patched at call time (see test_cli_sources)."""
    monkeypatch.delenv("LLM_PRESERVER_ARCHIVE", raising=False)

    def invoke(*argv: str) -> Result:
        monkeypatch.setattr("llm_preserver.cli.sources_cmd.URL_POLICY", file_policy())
        return runner.invoke(app, ["sources", *argv])

    return invoke


@pytest.fixture
def archive(tmp_path: Path) -> Path:
    return new_archive(tmp_path)


def declared(archive: Path, tmp_path: Path) -> Upstream:
    """An upstream already added to ``archive`` (called in the test body)."""
    upstream = make_upstream(tmp_path)
    add_upstream(archive, upstream.url)
    return upstream


def envelope(result) -> dict:
    loaded: dict = json.loads(result.stdout)
    return loaded


def test_sync_json_lists_each_moved_ref(
    cli: Callable[..., Result], archive: Path, tmp_path: Path
) -> None:
    upstream = declared(archive, tmp_path)
    old_main = upstream.tip("main")
    new_main = upstream.commit()

    result = cli("sync", str(archive), "--json")

    assert result.exit_code == 0, result.output
    doc = envelope(result)
    assert doc["schema"] == "llm-preserver.sources.sync/1"
    assert doc["data"]["plan"] is False
    (repo,) = doc["data"]["repos"]
    assert set(repo) >= {"url", "path", "moved", "error"}
    assert repo["url"] == upstream.url
    assert Path(repo["path"]).is_absolute()
    assert repo["error"] is None
    assert {"ref": "refs/heads/main", "old": old_main, "new": new_main} in repo["moved"]
    for line in result.stderr.splitlines():
        if line.strip():
            assert isinstance(json.loads(line), dict)


def test_sync_human_text_and_json_agree(
    cli: Callable[..., Result], archive: Path, tmp_path: Path
) -> None:
    declared(archive, tmp_path)
    as_text = cli("sync", str(archive))  # nothing new: both runs are no-ops
    as_json = cli("sync", str(archive), "--json")

    assert as_text.exit_code == as_json.exit_code == 0
    message = envelope(as_json)["message"]
    assert message
    assert message in click.unstyle(as_text.output)


def test_sync_url_option_is_repeatable_and_refuses_an_undeclared_url(
    cli: Callable[..., Result], archive: Path, tmp_path: Path
) -> None:
    upstream = declared(archive, tmp_path)
    stranger = make_upstream(tmp_path, repo="stranger").url

    as_text = cli("sync", str(archive), "--url", upstream.url, "--url", stranger)
    as_json = cli("sync", str(archive), "--url", upstream.url, "--url", stranger, "--json")

    assert as_text.exit_code == as_json.exit_code == 2
    assert envelope(as_json)["fault_domain"] == "user-input"


def test_sync_json_with_a_failing_repo_is_not_ok_and_names_its_fault_domain(
    cli: Callable[..., Result], archive: Path, tmp_path: Path
) -> None:
    upstream = declared(archive, tmp_path)
    shutil.rmtree(upstream.bare)  # the fetch now fails remote-side (exit 4)

    result = cli("sync", str(archive), "--json")

    assert result.exit_code == 4, result.output
    doc = envelope(result)
    assert (doc["ok"], doc["exit_code"], doc["fault_domain"]) == (False, 4, "hub-side")
    (repo,) = doc["data"]["repos"]
    assert repo["error"]


def test_sync_plan_reports_moves_and_fetches_nothing(
    cli: Callable[..., Result], archive: Path, tmp_path: Path
) -> None:
    upstream = declared(archive, tmp_path)
    old_main = upstream.tip("main")
    new_main = upstream.commit()

    result = cli("sync", str(archive), "--plan", "--json")

    assert result.exit_code == 0, result.output
    doc = envelope(result)
    assert doc["data"]["plan"] is True
    (repo,) = doc["data"]["repos"]
    assert {"ref": "refs/heads/main", "old": old_main, "new": new_main} in repo["moved"]


def test_list_json_reports_every_field(
    cli: Callable[..., Result], archive: Path, tmp_path: Path
) -> None:
    upstream = declared(archive, tmp_path)
    result = cli("list", str(archive), "--json")

    assert result.exit_code == 0, result.output
    doc = envelope(result)
    assert doc["schema"] == "llm-preserver.sources.list/1"
    (entry,) = doc["data"]["sources"]
    assert set(entry) >= {"url", "path", "added_at", "last_synced_at", "size_bytes", "pins"}
    assert entry["url"] == upstream.url
    assert Path(entry["path"]).resolve() == source_dir(archive, upstream).resolve()
    assert is_iso_utc(entry["last_synced_at"])
    assert isinstance(entry["size_bytes"], int)
    assert entry["size_bytes"] > 0
    assert entry["pins"] == []


def test_list_human_text_and_json_agree(
    cli: Callable[..., Result], archive: Path, tmp_path: Path
) -> None:
    upstream = declared(archive, tmp_path)
    as_text = cli("list", str(archive))
    as_json = cli("list", str(archive), "--json")

    assert as_text.exit_code == as_json.exit_code == 0
    text = click.unstyle(as_text.output)
    assert envelope(as_json)["message"] in text
    assert upstream.url in text


def test_list_names_undeclared_repo_directories_either_way(
    cli: Callable[..., Result], archive: Path, tmp_path: Path
) -> None:
    declared(archive, tmp_path)
    stray = archive / "sources" / "other.test" / "someone" / "stray.git"
    stray.mkdir(parents=True)

    as_text = cli("list", str(archive))
    as_json = cli("list", str(archive), "--json")

    assert as_text.exit_code == as_json.exit_code == 0
    assert envelope(as_json)["data"]["undeclared"] == [str(stray)]
    text = click.unstyle(as_text.output)
    assert str(stray) in text
    assert "undeclared" in text.lower()
    assert stray.is_dir()


def test_sync_reports_a_failed_stamp_apart_from_its_moves_either_way(
    cli: Callable[..., Result], archive: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from llm_preserver.sources.errors import SourceEnvError

    upstream = declared(archive, tmp_path)
    upstream.commit()

    def refuse(*args: object, **kwargs: object) -> None:
        raise SourceEnvError("another update of sources/sources.json is running")

    monkeypatch.setattr("llm_preserver.sources.sync_record.update_sources", refuse)

    as_json = cli("sync", str(archive), "--json")  # first: it does the moving
    as_text = cli("sync", str(archive))

    assert as_text.exit_code == as_json.exit_code == 3
    (repo,) = envelope(as_json)["data"]["repos"]
    assert repo["error"] is None
    assert repo["moved"]
    assert "another update" in repo["stamp_error"]
    assert "not recorded" in click.unstyle(as_text.output)


FAILED_AT = "2026-12-01T10:00:00Z"
FAILURE_TEXT = "fetching the engine failed: fatal: could not read from remote repository"


@pytest.mark.parametrize(
    ("synced_at", "shown"),
    [("2026-11-20T09:00:00Z", True), ("2026-12-02T09:00:00Z", False)],
    ids=["failure-newer", "failure-older"],
)
def test_list_shows_a_failure_newer_than_the_last_success_and_json_always_carries_it(
    cli: Callable[..., Result], archive: Path, tmp_path: Path, synced_at: str, shown: bool
) -> None:
    upstream = declared(archive, tmp_path)
    plant_sync_failure(archive, upstream.url, at=FAILED_AT, error=FAILURE_TEXT, synced_at=synced_at)

    as_text = cli("list", str(archive))
    as_json = cli("list", str(archive), "--json")

    assert as_text.exit_code == as_json.exit_code == 0, as_text.output
    (entry,) = envelope(as_json)["data"]["sources"]
    assert entry["last_sync_failure"] == {"at": FAILED_AT, "error": FAILURE_TEXT, "exit_code": 4}
    text = click.unstyle(as_text.output)
    (dates,) = [line for line in text.splitlines() if f"last synced: {synced_at}" in line]
    if shown:
        assert f"sync failed: {FAILED_AT}" in dates, text
    else:
        assert "sync failed" not in text, text


def test_sync_text_says_when_a_failure_could_not_be_recorded(
    cli: Callable[..., Result], archive: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from llm_preserver.sources.errors import SourceEnvError

    upstream = declared(archive, tmp_path)
    shutil.rmtree(upstream.bare)  # the fetch now fails remote-side (exit 4)

    def refuse(*args: object, **kwargs: object) -> None:
        raise SourceEnvError("another update of sources/sources.json is running")

    monkeypatch.setattr("llm_preserver.sources.sync_record.update_sources", refuse)

    result = cli("sync", str(archive))

    assert result.exit_code == 4, result.output
    text = click.unstyle(result.output)
    assert "the failure was not recorded: another update" in text, text
