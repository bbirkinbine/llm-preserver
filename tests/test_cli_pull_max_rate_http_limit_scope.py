"""Specs 0028 criterion 11 and 0029 criterion 1: what the over-limit check covers, and ``env -u``.

Two guards the 0028 second review round found unpinned:

- **Scope is the to-download set.** Files in the plan that are already
  archived are not part of the check: a capped re-pull of a repo whose
  over-limit file is archived goes ahead (or is a plain no-op), with no
  deferral and no refusal. Passing every *selected* file instead of
  ``to_download`` survived the whole earlier suite, so each run here is
  paired with the same capped pull on an archive that does not hold the
  file, which defers it (spec 0029) or, when only docs would be left,
  refuses (spec 0029 criterion 9, 0028's refusal).
- **The recovery's ``env -u LLM_PRESERVER_MAX_RATE`` is load-bearing**
  even when the flag set the cap. With ``--max-rate 100K`` and the
  variable exported at ``1M``, the printed command run in that same
  shell must pull the file uncapped. ``env -u`` is emulated by deleting
  the variable before invoking what follows the prefix; the control
  runs the same arguments with the variable still set, which is the
  command a prefix-less recovery would have been, and is refused. These
  select BIG alone, so the capped pull is a docs-only refusal.

The fake's sizes and runners live in ``http_limit_sized_hub``.
"""

import shutil

import click
import pytest
from fake_hub import FULL_COMMIT_HASH
from http_limit_shapes import (
    PLAN_DEFERRED_LEAD_IN,
    RERUN_UNCAPPED_LEAD_IN,
    assert_uncapped_rerun,
    deferred_command_lines,
    lines_under,
    pasted_args,
    planning_warning_lines,
    recovery_argv,
)
from http_limit_sized_hub import (
    BIG,
    ONLY_BIG,
    ONLY_BIG_YES,
    OVER,
    PATTERNS,
    README,
    ROOMY_DISK,
    SELECT,
    SMALL,
    SizedHub,
    fresh,
    over_limit_mentions,
    recovery_lines,
    run_capped,
    run_uncapped,
)
from max_rate_cli_shapes import ENV_NAME, clear_env, install_recorder, lines_of, pull
from progress_cli_shapes import REPO_ID, reset_cli_logging, runner

from llm_preserver.cli import app


@pytest.fixture(autouse=True)
def _no_inherited_cap_and_room_on_disk(monkeypatch):
    clear_env(monkeypatch)
    monkeypatch.setattr(shutil, "disk_usage", lambda path: ROOMY_DISK)


def archive_holding_big(tmp_path, monkeypatch, name):
    """An archive whose record holds BIG, pulled uncapped at its honest size."""
    archive = fresh(tmp_path, name)
    _client, result = run_uncapped(
        archive, monkeypatch, {}, *ONLY_BIG, "--yes", download_error=None
    )
    assert result.exit_code == 0, click.unstyle(result.output)
    return archive


def rerun_lines(result):
    """The docs-only refusal's one ``to run this pull without the cap`` line (spec 0029)."""
    return lines_under(lines_of(result), RERUN_UNCAPPED_LEAD_IN)


def lines_naming_big(result, archive):
    """Lines that name BIG, with the archive's path normalized so two archives compare."""
    out = click.unstyle(result.output).replace(str(archive.resolve()), "<ARCHIVE>")
    return [line for line in out.replace(str(archive), "<ARCHIVE>").splitlines() if BIG in line]


def assert_no_over_limit_text(capped, capped_archive, plain, plain_archive):
    """No recovery for BIG, and BIG is named exactly as an uncapped run names it.

    The differential matters for ``--plan``, whose report lists an
    archived file with its hub-declared size: that line is not over-limit
    text, and it appears uncapped too.
    """
    assert recovery_lines(capped, BIG) == [], click.unstyle(capped.output)
    assert rerun_lines(capped) == [], click.unstyle(capped.output)
    assert lines_naming_big(capped, capped_archive) == lines_naming_big(plain, plain_archive)


def test_an_archived_over_limit_file_does_not_refuse_a_capped_pull_of_new_files(
    tmp_path, monkeypatch
):
    plain_archive = archive_holding_big(tmp_path, monkeypatch, "plain")
    _p, plain = run_uncapped(plain_archive, monkeypatch, {BIG: OVER}, *SELECT, download_error=None)
    archive = archive_holding_big(tmp_path, monkeypatch, "held")

    client, result = run_capped(archive, monkeypatch, {BIG: OVER}, *SELECT, download_error=None)

    assert result.exit_code == plain.exit_code == 0, click.unstyle(result.output)
    assert client.download_calls == [SMALL]
    assert_no_over_limit_text(result, archive, plain, plain_archive)


def test_the_same_capped_pull_defers_the_file_when_it_is_not_archived(tmp_path, monkeypatch):
    """Control for the test above: only the archive's contents differ (spec 0029)."""
    archive = fresh(tmp_path, "empty")
    client, result = run_capped(archive, monkeypatch, {BIG: OVER}, *SELECT, download_error=None)

    assert result.exit_code == 0, click.unstyle(result.output)
    assert client.download_calls == [SMALL, README]
    assert recovery_lines(result, BIG) == [], click.unstyle(result.output)
    assert any(BIG in line for line in planning_warning_lines(lines_of(result)))
    assert over_limit_mentions(result, BIG, OVER), click.unstyle(result.output)
    found = deferred_command_lines(lines_of(result))
    assert len(found) == 1, click.unstyle(result.output)
    argv = recovery_argv(found[0])
    assert argv is not None
    assert_uncapped_rerun(
        revision=FULL_COMMIT_HASH,
        argv=argv,
        repo_id=REPO_ID,
        archive=archive,
        include=["*Q4_K_M*", "*Q8_0*"],
    )


def test_a_capped_no_op_re_pull_of_an_archived_over_limit_file_is_not_refused(
    tmp_path, monkeypatch
):
    plain_archive = archive_holding_big(tmp_path, monkeypatch, "plain")
    _p, plain = run_uncapped(plain_archive, monkeypatch, {BIG: OVER}, *ONLY_BIG, "--yes")
    archive = archive_holding_big(tmp_path, monkeypatch, "held")

    client, result = run_capped(archive, monkeypatch, {BIG: OVER}, *ONLY_BIG, "--yes")

    assert result.exit_code == 0, click.unstyle(result.output)
    assert client.download_calls == []
    assert "nothing new to pull" in click.unstyle(result.output)
    assert_no_over_limit_text(result, archive, plain, plain_archive)


def test_the_same_capped_single_file_pull_is_refused_on_an_empty_archive(tmp_path, monkeypatch):
    """Control for the no-op test above."""
    client, result = run_capped(fresh(tmp_path, "empty"), monkeypatch, {BIG: OVER}, *ONLY_BIG_YES)

    assert result.exit_code == 2, click.unstyle(result.output)
    assert client.download_calls == []
    assert len(rerun_lines(result)) == 1, click.unstyle(result.output)


def test_an_archived_over_limit_file_is_left_out_of_a_capped_plan_report(tmp_path, monkeypatch):
    plain_archive = archive_holding_big(tmp_path, monkeypatch, "plain")
    _p, plain = run_uncapped(plain_archive, monkeypatch, {BIG: OVER}, "--plan", *PATTERNS)
    archive = archive_holding_big(tmp_path, monkeypatch, "held")
    _a, held = run_capped(archive, monkeypatch, {BIG: OVER}, "--plan", *PATTERNS)
    _b, empty = run_capped(fresh(tmp_path, "empty"), monkeypatch, {BIG: OVER}, "--plan", *PATTERNS)

    assert held.exit_code == plain.exit_code == empty.exit_code == 0, click.unstyle(held.output)
    assert_no_over_limit_text(held, archive, plain, plain_archive)
    # Spec 0029: the plan defers BIG on the empty archive and prints its command.
    assert recovery_lines(empty, BIG) == [], click.unstyle(empty.output)
    planned = deferred_command_lines(lines_of(empty), PLAN_DEFERRED_LEAD_IN)
    assert len(planned) == 1, click.unstyle(empty.output)
    assert deferred_command_lines(lines_of(held), PLAN_DEFERRED_LEAD_IN) == []


# --- the env -u prefix, whichever source set the cap ------------------------


def flag_cap_over_exported_env(tmp_path, monkeypatch):
    """The reviewer's case: ``--max-rate 100K`` with the variable exported at 1M."""
    monkeypatch.setenv(ENV_NAME, "1M")
    archive = fresh(tmp_path, "both")
    install_recorder(monkeypatch, _sized())
    stopped = pull(archive, "--max-rate", "100K", *ONLY_BIG_YES)
    assert stopped.exit_code == 2, click.unstyle(stopped.output)
    found = rerun_lines(stopped)
    assert len(found) == 1, click.unstyle(stopped.output)
    argv = recovery_argv(found[0])
    assert argv is not None
    return argv


def _sized():
    return SizedHub({BIG: OVER})


def invoke(args):
    reset_cli_logging()
    return runner.invoke(app, args)


def test_a_flag_cap_over_an_exported_env_prints_the_env_u_prefix(tmp_path, monkeypatch):
    argv = flag_cap_over_exported_env(tmp_path, monkeypatch)

    assert argv[:3] == ["env", "-u", ENV_NAME], argv
    assert argv[3:6] == ["llm-preserver", "pull", REPO_ID], argv


def test_the_printed_recovery_pulls_the_file_uncapped_in_that_shell(tmp_path, monkeypatch):
    argv = flag_cap_over_exported_env(tmp_path, monkeypatch)

    client = _sized()
    install_recorder(monkeypatch, client)
    monkeypatch.delenv(ENV_NAME)  # what `env -u LLM_PRESERVER_MAX_RATE` does
    recovered = invoke(pasted_args(argv))

    assert recovered.exit_code == 130, click.unstyle(recovered.output)  # Ctrl-C at download 1
    assert client.download_calls == [BIG]
    assert rerun_lines(recovered) == []


def test_without_the_prefix_the_same_command_runs_capped_and_is_refused_again(
    tmp_path, monkeypatch
):
    """Control: the variable still set is what a prefix-less recovery would have met."""
    argv = flag_cap_over_exported_env(tmp_path, monkeypatch)

    client = _sized()
    install_recorder(monkeypatch, client)
    again = invoke(pasted_args(argv))  # ENV_NAME is still 1M

    assert again.exit_code == 2, click.unstyle(again.output)
    assert client.download_calls == []
