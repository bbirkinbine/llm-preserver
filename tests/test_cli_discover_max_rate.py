"""Spec 0028 criterion 10: ``discover --max-rate`` hands the cap to the pull.

``discover`` builds the one hub client its pull uses, so the cap must
reach that build (``HubClient(max_rate=...)``), the forced resume hint
(spec 0007: discover always prints it), and criterion 4's INFO line.
The env var is honored the same way; an invalid value is exit 2 before
the archive check.
"""

import click
import pytest
from max_rate_cli_shapes import (
    ENV_NAME,
    RATE_TEXT,
    cap_info_lines,
    clear_env,
    command_of,
    install_recorder,
    lines_of,
    max_rate,
    rate_pair_at,
    sole_cap_line,
    sole_hint,
)
from progress_cli_shapes import REPO_ID, HookedHub, new_archive, reset_cli_logging, runner

from llm_preserver.cli import app
from llm_preserver.hub_discovery import ModelSummary

# search pick 1 -> tree 0 (pull this repo) -> 1 (pick files) -> patterns -> confirms
DISCOVER_PICK_FILES = "1\n0\n1\n*Q4_K_M*\ny\ny\n"


@pytest.fixture(autouse=True)
def _no_inherited_cap(monkeypatch):
    clear_env(monkeypatch)


def searchable_hub():
    hit = ModelSummary(
        repo_id=REPO_ID, downloads=41, last_modified=None, gated=None, base_model=None
    )
    return HookedHub(search_results=[hit])


def discover(archive, *args, stdin=None):
    reset_cli_logging()
    return runner.invoke(app, ["discover", "tiny", str(archive), *args], input=stdin)


def rate_value(argv):
    at = rate_pair_at(argv)
    assert at is not None, argv
    return argv[at + 1]


def test_discover_help_lists_the_flag():
    result = runner.invoke(app, ["discover", "--help"])

    assert result.exit_code == 0
    assert "--max-rate" in click.unstyle(result.output)


def test_discover_builds_its_client_with_the_flag_cap(tmp_path, monkeypatch):
    recorder = install_recorder(monkeypatch, searchable_hub())

    result = discover(new_archive(tmp_path), "--max-rate", RATE_TEXT, stdin=DISCOVER_PICK_FILES)

    assert result.exit_code == 0, click.unstyle(result.output)
    assert recorder.calls == [((), {"max_rate": max_rate()})]


def test_discover_passes_the_cap_to_the_pulls_hint_and_info_line(tmp_path, monkeypatch):
    client = searchable_hub()
    install_recorder(monkeypatch, client)

    result = discover(new_archive(tmp_path), "--max-rate", "20m", stdin=DISCOVER_PICK_FILES)

    assert result.exit_code == 0, click.unstyle(result.output)
    assert client.download_calls  # positive control: the walk reached the pull
    hint = sole_hint(result)
    assert rate_value(command_of(hint)) == RATE_TEXT
    line = sole_cap_line(result)
    assert RATE_TEXT in line and "--max-rate" in line


def test_discover_honors_the_env_var_the_same_way(tmp_path, monkeypatch):
    recorder = install_recorder(monkeypatch, searchable_hub())
    monkeypatch.setenv(ENV_NAME, "20m")

    result = discover(new_archive(tmp_path), stdin=DISCOVER_PICK_FILES)

    assert result.exit_code == 0, click.unstyle(result.output)
    assert recorder.calls == [((), {"max_rate": max_rate()})]
    hint = sole_hint(result)
    assert rate_value(command_of(hint)) == RATE_TEXT
    line = sole_cap_line(result)
    assert ENV_NAME in line


def test_an_uncapped_discover_builds_the_client_with_no_arguments(tmp_path, monkeypatch):
    recorder = install_recorder(monkeypatch, searchable_hub())

    result = discover(new_archive(tmp_path), stdin=DISCOVER_PICK_FILES)

    assert result.exit_code == 0, click.unstyle(result.output)
    assert recorder.calls == [((), {})]
    hint = sole_hint(result)
    assert "--max-rate" not in command_of(hint)
    assert cap_info_lines(lines_of(result)) == []


@pytest.mark.parametrize("source", ["flag", "env"])
def test_an_invalid_rate_is_refused_at_exit_2_before_the_archive_check(
    tmp_path, monkeypatch, source
):
    recorder = install_recorder(monkeypatch, searchable_hub())
    args = ["--max-rate=20"] if source == "flag" else []
    if source == "env":
        monkeypatch.setenv(ENV_NAME, "20")

    result = discover(tmp_path / "no-archive", *args)

    out = click.unstyle(result.output)
    assert result.exit_code == 2, out
    assert "No such option" not in out
    assert ("--max-rate" if source == "flag" else ENV_NAME) in out
    assert "K, M, or G" in out
    assert "Traceback" not in out
    assert recorder.calls == []
