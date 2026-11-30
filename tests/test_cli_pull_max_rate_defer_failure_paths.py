"""Spec 0029 criterion 5: only a finished capped pull prints the uncapped command.

An interrupted, failed, or declined capped pull prints only what it
printed before spec 0029 (the capped resume, or nothing), never the
uncapped follow-up. Split from ``test_cli_pull_max_rate_defer_end_lines``
at the file-size cap.
"""

import re
import shutil

import click
import pytest
from http_limit_shapes import (
    deferred_command_lines,
    planning_warning_lines,
)
from http_limit_sized_hub import (
    BIG,
    OVER,
    ROOMY_DISK,
    SELECT,
    SizedHub,
    fresh,
    resume_line_with_cap,
    run_capped,
)
from max_rate_cli_shapes import (
    ENV_NAME,
    RATE_TEXT,
    RESUME,
    clear_env,
    install_recorder,
    lines_of,
    pull,
)

from llm_preserver.hub import PullEnvError
from llm_preserver.pull_preflight import human_size

TYPED = ["*Q4_K_M*", "*Q8_0*"]
END_WARNING = re.compile(
    rf"^WARNING: deferred 1 file \({re.escape(human_size(OVER))}\) over the plain-HTTP limit; "
    r"(it is|they are) not archived yet$"
)


@pytest.fixture(autouse=True)
def _no_inherited_cap_and_room_on_disk(monkeypatch):
    clear_env(monkeypatch)
    monkeypatch.setattr(shutil, "disk_usage", lambda path: ROOMY_DISK)


# --- criterion 5: only the success path prints the deferred command ---------


def no_deferred_command(result):
    lines = lines_of(result)
    assert deferred_command_lines(lines) == [], "\n".join(lines)
    assert not any(f"env -u {ENV_NAME}" in line for line in lines), "\n".join(lines)


def test_ctrl_c_prints_only_the_capped_resume(tmp_path, monkeypatch):
    _client, result = run_capped(fresh(tmp_path, "c"), monkeypatch, {BIG: OVER}, *SELECT)

    assert result.exit_code == 130, click.unstyle(result.output)
    assert any(BIG in line for line in planning_warning_lines(lines_of(result)))  # deferred
    no_deferred_command(result)
    resume_line_with_cap(lines_of(result)[-1], RESUME)


def test_a_failed_capped_pull_prints_no_deferred_command(tmp_path, monkeypatch):
    error = PullEnvError("local filesystem failure during pull: disk full")
    _client, result = run_capped(
        fresh(tmp_path, "f"), monkeypatch, {BIG: OVER}, *SELECT, download_error=error
    )

    assert result.exit_code == 3, click.unstyle(result.output)
    assert any(BIG in line for line in planning_warning_lines(lines_of(result)))  # deferred
    no_deferred_command(result)


def test_a_declined_size_confirmation_prints_no_deferred_command(tmp_path, monkeypatch):
    client = SizedHub({BIG: OVER}, download_error=None)
    install_recorder(monkeypatch, client)
    selection = ("--include", "*Q4_K_M*", "--include", "*Q8_0*")

    declined = pull(fresh(tmp_path, "d"), "--max-rate", RATE_TEXT, *selection, stdin="n\n")

    assert declined.exit_code == 0, click.unstyle(declined.output)
    assert "nothing pulled: size confirmation declined" in click.unstyle(declined.output)
    assert client.download_calls == []
    assert any(BIG in line for line in planning_warning_lines(lines_of(declined)))  # deferred
    no_deferred_command(declined)
