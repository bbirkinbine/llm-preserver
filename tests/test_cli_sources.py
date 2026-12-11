"""CLI wiring for ``sources add`` (spec 0031 criteria 1, 5, 6a, 9b, 9c).

One wiring test per contract point; the rules themselves are pinned at
the library level (``test_sources_add.py``, ``test_envelope.py``,
``test_source_urls.py``). ``sync`` and ``list`` wiring live in
``test_cli_sources_sync_list.py`` (300-line rule).

Contract: the archive path comes last (``LLM_PRESERVER_ARCHIVE``
fallback); ``--json`` writes exactly one ADR 0005 envelope to stdout
and JSON lines on stderr; exit codes match with and without ``--json``;
the human text carries the envelope's ``message``; a held claim exits 3
naming the activity. ``schema`` is ``llm-preserver.sources.<sub>/1``.

The test seam: ``llm_preserver.cli.sources_cmd.URL_POLICY`` is read at
call time (like ``cli.HubClient``), so a test swaps in the ``file://``
policy. Output is ``click.unstyle``d before substring asserts.

Expected red (test-first): no ``sources`` command group and no
``llm_preserver.cli.sources_cmd`` module yet.
"""

import json
from collections.abc import Callable
from pathlib import Path

import click
import pytest
from git_shapes import Upstream, make_upstream
from pull_claim_shapes import OTHER_USER_PID, holder, install_kill, pin_host, plant
from sources_shapes import (
    USERINFO_LEAKS,
    add_upstream,
    file_policy,
    new_archive,
    read_marker,
    source_dir,
)
from typer.testing import CliRunner, Result

from llm_preserver.cli import app

runner = CliRunner()

CLAIM = ".llm-preserver-pull.json"


@pytest.fixture
def cli(monkeypatch: pytest.MonkeyPatch) -> Callable[..., Result]:
    """``llm-preserver sources <argv>`` under the test ``file://`` policy.

    The seam is patched at call time, inside the test, so a missing
    planned module fails the test itself rather than its setup.
    """
    monkeypatch.delenv("LLM_PRESERVER_ARCHIVE", raising=False)

    def invoke(*argv: str) -> Result:
        monkeypatch.setattr("llm_preserver.cli.sources_cmd.URL_POLICY", file_policy())
        return runner.invoke(app, ["sources", *argv])

    return invoke


@pytest.fixture
def archive(tmp_path: Path) -> Path:
    return new_archive(tmp_path)


@pytest.fixture
def upstream(tmp_path: Path) -> Upstream:
    return make_upstream(tmp_path)


def envelope(result) -> dict:
    loaded: dict = json.loads(result.stdout)
    return loaded


def stderr_events(result) -> list[dict]:
    return [json.loads(line) for line in result.stderr.splitlines() if line.strip()]


def human(result) -> str:
    return click.unstyle(result.output)


def test_add_json_is_one_envelope_on_stdout_and_json_lines_on_stderr(
    cli: Callable[..., Result], archive: Path, upstream: Upstream
) -> None:
    result = cli("add", upstream.url, str(archive), "--json")

    assert result.exit_code == 0, result.output
    doc = envelope(result)
    assert doc["schema"] == "llm-preserver.sources.add/1"
    assert (doc["ok"], doc["exit_code"], doc["fault_domain"]) == (True, 0, "success")
    assert set(doc["data"]) >= {"url", "path", "changed", "plan"}
    assert doc["data"]["url"] == upstream.url
    assert Path(doc["data"]["path"]).is_absolute()
    assert Path(doc["data"]["path"]).resolve() == source_dir(archive, upstream).resolve()
    assert (doc["data"]["changed"], doc["data"]["plan"]) == (True, False)
    events = stderr_events(result)
    assert events, "a fetch reports at least its start and end on stderr"
    assert all(isinstance(event, dict) for event in events)


def test_add_human_text_and_json_agree(
    cli: Callable[..., Result], archive: Path, upstream: Upstream
) -> None:
    add_upstream(archive, upstream.url)  # both runs below are the same no-op

    as_text = cli("add", upstream.url, str(archive))
    as_json = cli("add", upstream.url, str(archive), "--json")

    assert as_text.exit_code == as_json.exit_code == 0
    doc = envelope(as_json)
    assert doc["data"]["changed"] is False
    assert doc["message"]
    assert doc["message"] in human(as_text)


@pytest.mark.parametrize(
    ("url", "secrets"),
    [("http://github.com/acme/engine", ["s3cret"]), *USERINFO_LEAKS],
)
def test_a_refused_url_exits_two_either_way_and_never_echoes_userinfo(
    cli: Callable[..., Result], archive: Path, url: str, secrets: list[str]
) -> None:
    as_text = cli("add", url, str(archive))
    as_json = cli("add", url, str(archive), "--json")

    assert as_text.exit_code == as_json.exit_code == 2
    doc = envelope(as_json)
    assert (doc["ok"], doc["exit_code"], doc["fault_domain"]) == (False, 2, "user-input")
    for result in (as_text, as_json):
        for secret in secrets:
            assert secret not in result.output
            assert secret not in result.stderr
    assert not (archive / "sources").exists()


@pytest.mark.parametrize("extra", [[], ["--plan"]])
def test_add_on_a_marker_one_archive_exits_one_with_migrate_next(
    cli: Callable[..., Result], tmp_path: Path, upstream: Upstream, extra: list[str]
) -> None:
    # A --plan must not predict a success the real run would refuse.
    archive = new_archive(tmp_path, {"tool": "llm-preserver", "schema_version": 1})

    result = cli("add", upstream.url, str(archive), "--json", *extra)

    assert result.exit_code == 1
    doc = envelope(result)
    assert doc["fault_domain"] == "archive-usage"
    assert any("migrate" in step["argv"] for step in doc["next"])
    assert not (archive / "sources").exists()
    assert read_marker(archive)["schema_version"] == 1


def test_add_plan_writes_nothing(
    cli: Callable[..., Result], archive: Path, upstream: Upstream
) -> None:
    result = cli("add", upstream.url, str(archive), "--plan", "--json")

    assert result.exit_code == 0, result.output
    assert envelope(result)["data"]["plan"] is True
    assert not (archive / "sources").exists()


def test_the_archive_path_falls_back_to_the_environment(
    cli: Callable[..., Result], archive: Path, upstream: Upstream, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LLM_PRESERVER_ARCHIVE", str(archive))

    added = cli("add", upstream.url)
    listed = cli("list")

    assert added.exit_code == 0, added.output
    assert source_dir(archive, upstream).is_dir()
    assert listed.exit_code == 0, listed.output
    assert upstream.url in human(listed)


@pytest.mark.parametrize("activity", ["add", "sync", "pin"])
def test_a_held_repo_claim_exits_three_naming_the_activity(
    cli: Callable[..., Result],
    archive: Path,
    upstream: Upstream,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    activity: str,
) -> None:
    if activity != "add":
        add_upstream(archive, upstream.url)
    pin_host(monkeypatch)
    install_kill(monkeypatch)
    marker = source_dir(archive, upstream) / CLAIM
    plant(marker, holder(tmp_path, pid=OTHER_USER_PID, repo_id=upstream.url))
    argv = {
        "add": ["add", upstream.url, str(archive)],
        "sync": ["sync", str(archive)],
        "pin": ["pin", upstream.url, str(upstream.tip("main")), str(archive)],
    }[activity]

    as_text = cli(*argv)
    as_json = cli(*argv, "--json")

    assert as_text.exit_code == as_json.exit_code == 3
    assert f"another {activity} of" in human(as_text)
    assert "another pull" not in human(as_text)
    assert envelope(as_json)["fault_domain"] == "local-environment"
    assert marker.exists()  # never this run's to delete
