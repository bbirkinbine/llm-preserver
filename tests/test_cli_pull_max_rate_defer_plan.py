"""Spec 0029 criteria 6 and 9 in ``--plan``: a capped plan shows the deferral a real pull makes.

Deferred rows end in ``  — deferred: over the plain-HTTP limit`` (not
"already archived"); ``total to download`` and ``(N of M files)``
exclude them (M = selected minus deferred). After the report come the
WARNING header and per-file lines as ``warning: `` lines, then the
capped command (``to continue this pull later: ...``), and the deferred
command as the last line, under ``after the capped pull above has
finished, ...`` (a plan has no "this pull" that finished). Exit 0,
nothing downloaded. A docs-only remainder reports 0028's would-be-refused
warning and the one ``to run this pull without the cap`` command.
"""

import re
import shutil

import click
import pytest
from fake_hub import FULL_COMMIT_HASH
from http_limit_shapes import (
    DEFERRED_ROW_MARKER,
    LIMIT_TEXT,
    PLAN_DEFERRED_LEAD_IN,
    RERUN_UNCAPPED_LEAD_IN,
    assert_uncapped_rerun,
    deferred_command_lines,
    lines_under,
    recovery_argv,
    without_rate,
    without_revision,
)
from http_limit_sized_hub import (
    BIG,
    ONLY_BIG,
    OVER,
    PATTERNS,
    README_BYTES,
    ROOMY_DISK,
    SMALL,
    SMALL_BYTES,
    fresh,
    resume_line_with_cap,
    run_capped,
    run_uncapped,
)
from max_rate_cli_shapes import RESUME, clear_env, lines_of
from progress_cli_shapes import REPO_ID

from llm_preserver.pull_preflight import human_size

FETCHED = len(SMALL_BYTES) + len(README_BYTES)
HEADER = re.compile(
    rf"^warning: 1 file is over the {LIMIT_TEXT}-byte limit of the plain HTTP path --max-rate "
    rf"needs, so this pull will not download (it|them) \({re.escape(human_size(OVER))} deferred\):$"
)
BIG_ROW = f"warning:   {BIG} ({human_size(OVER)}, {OVER:,} bytes)"


@pytest.fixture(autouse=True)
def _no_inherited_cap_and_room_on_disk(monkeypatch):
    clear_env(monkeypatch)
    monkeypatch.setattr(shutil, "disk_usage", lambda path: ROOMY_DISK)


def planned(tmp_path, monkeypatch, *selection, name="plan"):
    archive = fresh(tmp_path, name)
    client, result = run_capped(archive, monkeypatch, {BIG: OVER}, "--plan", *selection)
    assert result.exit_code == 0, click.unstyle(result.output)
    assert client.download_calls == []
    return archive, lines_of(result)


def row_for(lines, hub_path):
    """The report's one ``  <size>  <path><marker>`` row for ``hub_path``."""
    found = [line for line in lines if line.startswith("  ") and f"  {hub_path}" in line]
    assert len(found) == 1, "\n".join(lines)
    return found[0]


def test_a_deferred_row_is_marked_deferred_not_already_archived(tmp_path, monkeypatch):
    _archive, lines = planned(tmp_path, monkeypatch, *PATTERNS)

    big = row_for(lines, BIG)
    assert big.endswith(f"{BIG}{DEFERRED_ROW_MARKER}"), big
    assert "already archived" not in big
    assert DEFERRED_ROW_MARKER not in row_for(lines, SMALL)


def test_the_totals_exclude_the_deferred_file(tmp_path, monkeypatch):
    _archive, lines = planned(tmp_path, monkeypatch, *PATTERNS)

    assert f"total to download: {human_size(FETCHED)} (2 of 2 files)" in lines, "\n".join(lines)


def test_the_warning_block_follows_the_report_then_both_commands_deferred_last(
    tmp_path, monkeypatch
):
    archive, lines = planned(tmp_path, monkeypatch, *PATTERNS)

    closing = next(i for i, line in enumerate(lines) if line.startswith("plan only:"))
    header = next(i for i, line in enumerate(lines) if HEADER.match(line))
    assert closing < header, "\n".join(lines)
    assert lines[header + 1] == BIG_ROW
    capped = resume_line_with_cap(lines[-2], RESUME)
    assert lines[-1].startswith(f"{PLAN_DEFERRED_LEAD_IN}: "), lines[-1]
    argv = recovery_argv(lines[-1])
    assert argv is not None
    assert_uncapped_rerun(
        revision=FULL_COMMIT_HASH,
        argv=argv,
        repo_id=REPO_ID,
        archive=archive,
        include=list(PATTERNS[1::2]),
    )
    assert without_revision(argv[3:], FULL_COMMIT_HASH) == without_rate(capped)


def test_the_plan_prints_exactly_one_capped_command_and_one_deferred_command(tmp_path, monkeypatch):
    _archive, lines = planned(tmp_path, monkeypatch, *PATTERNS)

    assert len([line for line in lines if line.startswith(f"{RESUME}: ")]) == 1, lines
    assert len(deferred_command_lines(lines, PLAN_DEFERRED_LEAD_IN)) == 1, lines
    assert deferred_command_lines(lines) == []  # a plan has no "this pull" that finished
    assert recovery_lines_named(lines) == []


def recovery_lines_named(lines):
    """0028's one-file refusal lines: none when the plan defers."""
    return [line for line in lines if line.startswith("to pull just this file without the cap")]


def test_an_uncapped_plan_marks_nothing_deferred(tmp_path, monkeypatch):
    """Control: the same selection uncapped downloads BIG and prints no deferral."""
    _client, plain = run_uncapped(
        fresh(tmp_path, "p"), monkeypatch, {BIG: OVER}, "--plan", *PATTERNS
    )

    lines = lines_of(plain)
    assert plain.exit_code == 0, click.unstyle(plain.output)
    assert not any(DEFERRED_ROW_MARKER in line for line in lines)
    assert f"total to download: {human_size(FETCHED + OVER)} (3 of 3 files)" in lines
    assert deferred_command_lines(lines, PLAN_DEFERRED_LEAD_IN) == []


# --- criterion 9 in --plan: a docs-only remainder would be refused -----------


def test_a_docs_only_remainder_reports_the_refusal_and_the_one_uncapped_command(
    tmp_path, monkeypatch
):
    archive, lines = planned(tmp_path, monkeypatch, *ONLY_BIG)

    out = "\n".join(lines)
    assert "so the capped pull would be refused before downloading anything" in out, out
    assert deferred_command_lines(lines, PLAN_DEFERRED_LEAD_IN) == [], out
    assert recovery_lines_named(lines) == [], out
    found = lines_under(lines, RERUN_UNCAPPED_LEAD_IN)
    assert len(found) == 1, out
    assert lines[-1] == found[0]  # nothing after it: no capped resume
    assert not any(line.startswith(f"{RESUME}: ") for line in lines), out
    argv = recovery_argv(found[0])
    assert argv is not None
    assert_uncapped_rerun(argv, repo_id=REPO_ID, archive=archive, include=list(ONLY_BIG[1::2]))


def test_the_docs_only_plan_and_the_deferring_plan_differ_only_by_the_selection(
    tmp_path, monkeypatch
):
    """The refusal wording appears for ONLY_BIG and not for the selection that keeps SMALL."""
    _a, docs_only = planned(tmp_path, monkeypatch, *ONLY_BIG, name="docs")
    _b, deferring = planned(tmp_path, monkeypatch, *PATTERNS, name="defer")

    refusal = "so the capped pull would be refused before downloading anything"
    assert any(refusal in line for line in docs_only)
    assert not any(refusal in line for line in deferring)
