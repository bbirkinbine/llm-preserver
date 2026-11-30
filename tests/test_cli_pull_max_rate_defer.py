"""Spec 0029 criteria 1, 2, 3, 8 and 11 at the CLI: a capped pull defers, warns, and goes on.

``SELECT`` takes SMALL and BIG; with BIG declared over the plain-HTTP
limit, a capped pull leaves BIG out, archives SMALL and the README at
exit 0, and says so in a WARNING block on stderr before the size
confirmation: a header naming the count, the limit, and the deferred
total, then one indented line per file with its size (Output contract).
Every total (the size question, the disk preflight) covers only what
this pull fetches. Each capped run is paired with an uncapped one,
which neither defers nor warns.
"""

import re
import shutil

import click
import pytest
from http_limit_shapes import (
    LIMIT_TEXT,
    WARNING_PREFIX,
    deferred_command_lines,
    planning_warning_lines,
)
from http_limit_sized_hub import (
    BIG,
    OVER,
    PATTERNS,
    README_BYTES,
    ROOMY_DISK,
    SELECT,
    SMALL,
    SMALL_BYTES,
    DiskUsage,
    SizedHub,
    fresh,
    gguf_files_under,
    model_dir_of,
    recorded_paths,
    run_capped,
    run_uncapped,
)
from max_rate_cli_shapes import (
    RATE_TEXT,
    RESUME,
    clear_env,
    command_of,
    install_recorder,
    lines_of,
    pull,
    sole_hint,
)
from progress_cli_shapes import REPO_ID, reset_cli_logging, runner

from llm_preserver.cli import app
from llm_preserver.hub_discovery import ModelSummary
from llm_preserver.pull_preflight import human_size

FETCHED = len(SMALL_BYTES) + len(README_BYTES)  # 37 B
SIZE_QUESTION = f"pull 2 of 2 files ({human_size(FETCHED)} to download) from {REPO_ID}?"
HEADER = re.compile(
    rf"^1 file is over the {LIMIT_TEXT}-byte limit of the plain HTTP path --max-rate needs, "
    rf"so this pull will not download (it|them) \({re.escape(human_size(OVER))} deferred\):$"
)
BIG_ROW = f"  {BIG} ({human_size(OVER)}, {OVER:,} bytes)"


@pytest.fixture(autouse=True)
def _no_inherited_cap_and_room_on_disk(monkeypatch):
    clear_env(monkeypatch)
    monkeypatch.setattr(shutil, "disk_usage", lambda path: ROOMY_DISK)


def capped_ok(tmp_path, monkeypatch, *args, stdin=None):
    archive = fresh(tmp_path, "capped")
    client = SizedHub({BIG: OVER}, download_error=None)
    install_recorder(monkeypatch, client)
    result = pull(archive, "--max-rate", RATE_TEXT, *args, stdin=stdin)
    return archive, client, result


def test_a_capped_pull_with_an_over_limit_file_exits_0_and_downloads_the_rest(
    tmp_path, monkeypatch
):
    archive, client, result = capped_ok(tmp_path, monkeypatch, *SELECT)

    assert result.exit_code == 0, click.unstyle(result.output)
    assert "Traceback" not in click.unstyle(result.output)
    assert client.download_calls == [SMALL, "README.md"]
    assert [p.name for p in gguf_files_under(archive)] == [SMALL]


def test_the_record_holds_no_entry_for_the_deferred_file(tmp_path, monkeypatch):
    archive, _client, result = capped_ok(tmp_path, monkeypatch, *SELECT)

    assert result.exit_code == 0, click.unstyle(result.output)
    paths = recorded_paths(model_dir_of(archive))
    assert any(path.endswith(SMALL) for path in paths), paths
    assert not any(path.endswith(BIG) for path in paths), paths


def test_the_warning_block_is_a_header_then_one_line_per_file_on_stderr(tmp_path, monkeypatch):
    _archive, _client, result = capped_ok(tmp_path, monkeypatch, *SELECT)

    assert result.exit_code == 0, click.unstyle(result.output)
    block = planning_warning_lines(lines_of(result))
    assert len(block) == 2, "\n".join(lines_of(result))
    assert HEADER.match(block[0]), block[0]
    assert block[1] == BIG_ROW
    assert WARNING_PREFIX in click.unstyle(result.stderr)


def test_the_warning_block_comes_before_the_size_question(tmp_path, monkeypatch):
    _archive, _client, result = capped_ok(tmp_path, monkeypatch, *PATTERNS, stdin="y\n")

    assert result.exit_code == 0, click.unstyle(result.output)
    out = click.unstyle(result.output)
    assert SIZE_QUESTION in out, out
    first_warning = out.index(WARNING_PREFIX)
    assert first_warning < out.index(SIZE_QUESTION)


def test_the_size_question_counts_only_the_files_this_pull_fetches(tmp_path, monkeypatch):
    """N of M: M is the selection (3) minus the deferred file; the bytes exclude it too."""
    _archive, _client, result = capped_ok(tmp_path, monkeypatch, *PATTERNS, stdin="y\n")

    out = click.unstyle(result.output)
    assert SIZE_QUESTION in out, out
    assert "of 3 files" not in out


def test_an_uncapped_pull_of_the_same_selection_prints_no_warning_block(tmp_path, monkeypatch):
    plain_client, plain = run_uncapped(fresh(tmp_path, "plain"), monkeypatch, {BIG: OVER}, *SELECT)
    _capped_client, capped = run_capped(
        fresh(tmp_path, "capped"), monkeypatch, {BIG: OVER}, *SELECT
    )

    assert plain.exit_code == 130, click.unstyle(plain.output)  # the Ctrl-C at download 1
    assert plain_client.download_calls == [SMALL]
    assert planning_warning_lines(lines_of(plain)) == []
    assert deferred_command_lines(lines_of(plain)) == []
    assert planning_warning_lines(lines_of(capped)) != [], click.unstyle(capped.output)


def test_the_disk_preflight_counts_only_the_fetched_files(tmp_path, monkeypatch):
    """Free space between what is fetched and fetched + deferred: capped passes, uncapped stops."""
    room = DiskUsage(10**6, 0, FETCHED + 1000)
    monkeypatch.setattr(shutil, "disk_usage", lambda path: room)

    _c, capped = run_capped(fresh(tmp_path, "c"), monkeypatch, {BIG: OVER}, *SELECT)
    _u, plain = run_uncapped(fresh(tmp_path, "u"), monkeypatch, {BIG: OVER}, *SELECT)

    assert plain.exit_code == 3, click.unstyle(plain.output)
    assert "not enough disk space" in click.unstyle(plain.output)
    assert capped.exit_code == 130, click.unstyle(capped.output)  # past the preflight
    assert "not enough disk space" not in click.unstyle(capped.output)


# --- criterion 11: interactive pull and the discover hand-off ---------------


def test_the_interactive_listing_shows_the_warning_and_keeps_the_hint_capped(tmp_path, monkeypatch):
    archive, client, result = capped_ok(tmp_path, monkeypatch, stdin="*Q4_K_M*,*Q8_0*\ny\n")

    out = click.unstyle(result.output)
    assert result.exit_code == 0, out
    assert client.download_calls == [SMALL, "README.md"]
    assert out.index(WARNING_PREFIX) < out.index(SIZE_QUESTION)
    hint = command_of(sole_hint(result))
    assert hint[hint.index("--max-rate") + 1] == RATE_TEXT
    assert str(archive.resolve()) in hint


# search pick 1 -> tree 0 (pull this repo) -> 1 (pick files) -> patterns -> size confirm
DISCOVER_DEFERS = "1\n0\n1\n*Q4_K_M*,*Q8_0*\ny\n"


def discover(archive, *args, stdin):
    reset_cli_logging()
    return runner.invoke(app, ["discover", "tiny", str(archive), *args], input=stdin)


def test_the_discover_hand_off_warns_before_the_size_question_and_hints_capped(
    tmp_path, monkeypatch
):
    hit = ModelSummary(
        repo_id=REPO_ID, downloads=41, last_modified=None, gated=None, base_model=None
    )
    client = SizedHub({BIG: OVER}, download_error=None, search_results=[hit])
    install_recorder(monkeypatch, client)

    result = discover(fresh(tmp_path, "d"), "--max-rate", RATE_TEXT, stdin=DISCOVER_DEFERS)

    out = click.unstyle(result.output)
    assert result.exit_code == 0, out
    assert client.download_calls == [SMALL, "README.md"]
    block = planning_warning_lines(lines_of(result))
    assert block and HEADER.match(block[0]), out
    assert out.index(WARNING_PREFIX) < out.index(SIZE_QUESTION)
    hint = command_of(sole_hint(result, RESUME))
    assert hint[hint.index("--max-rate") + 1] == RATE_TEXT


# --- criterion 9: an adopted weight is a weight left --------------------------


def test_an_adopted_weight_keeps_the_pull_from_the_docs_only_refusal(tmp_path, monkeypatch):
    """SMALL already on disk (unrecorded, hash matches) is adopted; README alone downloads."""
    archive = fresh(tmp_path, "adopt")
    on_disk = model_dir_of(archive) / "gguf" / SMALL
    on_disk.parent.mkdir(parents=True)
    on_disk.write_bytes(SMALL_BYTES)
    client = SizedHub({BIG: OVER}, download_error=None)
    install_recorder(monkeypatch, client)

    result = pull(archive, "--max-rate", RATE_TEXT, *SELECT)

    assert result.exit_code == 0, click.unstyle(result.output)
    assert client.download_calls == ["README.md"]
    assert any(path.endswith(SMALL) for path in recorded_paths(model_dir_of(archive)))
    assert deferred_command_lines(lines_of(result)) != []
