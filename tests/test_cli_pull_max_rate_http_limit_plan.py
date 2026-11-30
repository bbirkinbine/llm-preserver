"""Spec 0029 criterion 9: a capped pull left with only docs to fetch is refused, as 0028 did.

Spec 0028 refused every capped pull whose to-download set held a file
with a *declared* size over ``constants.MAX_HTTP_DOWNLOAD_SIZE``. Spec
0029 defers such files instead, and keeps the refusal for one case: when
the set left to fetch holds no weight file. These tests select BIG alone
(``ONLY_BIG``), so an over-limit BIG leaves only the README, and the
pull is refused at exit 2 during planning: before the size
confirmation, before any download call. The refusal names each such
file and its size, ends ``...refused before downloading anything: run
it without the cap with the command below``, and prints ONE line, the
capped pull's own shape without the cap (``to run this pull without the
cap: env -u LLM_PRESERVER_MAX_RATE llm-preserver pull ...``), which
finishes the whole pull in one run. Nothing follows it: no capped
resume (review round, 2026-11-30). Nothing is staged, so nothing is
lost. Capped ``--plan`` reports the same and exits 0. Deferral itself
is pinned in ``test_cli_pull_max_rate_defer*.py``.

Every refusal is paired with a run that is not refused: uncapped vs
capped, exactly at the limit vs one byte over, undeclared vs declared.
The fake's sizes and runners live in ``http_limit_sized_hub``.
"""

import shutil

import click
import pytest
from fake_hub import FULL_COMMIT_HASH
from http_limit_shapes import (
    DEFERRED_LEAD_IN,
    PLAN_DEFERRED_LEAD_IN,
    REFUSAL_TAIL,
    RERUN_UNCAPPED_LEAD_IN,
    assert_uncapped_rerun,
    deferred_command_lines,
    lines_under,
    recovery_argv,
)
from http_limit_sized_hub import (
    BIG,
    LIMIT,
    ODD,
    ONLY_BIG,
    ONLY_BIG_YES,
    OVER,
    PATTERNS,
    ROOMY_DISK,
    SELECT,
    SMALL,
    fresh,
    gguf_files_under,
    over_limit_mentions,
    recovery_lines,
    run_capped,
    run_uncapped,
)
from max_rate_cli_shapes import ENV_NAME, RATE_TEXT, RESUME, clear_env, lines_of
from progress_cli_shapes import REPO_ID

# The tail of pull_model's size confirmation ("pull 3 of 3 files (... to download) from <repo>?").
SIZE_QUESTION = f"to download) from {REPO_ID}?"
TYPED_BIG = list(ONLY_BIG[1::2])  # ["*Q8_0*"]


@pytest.fixture(autouse=True)
def _no_inherited_cap_and_room_on_disk(monkeypatch):
    clear_env(monkeypatch)
    monkeypatch.setattr(shutil, "disk_usage", lambda path: ROOMY_DISK)


def refused(result):
    out = click.unstyle(result.output)
    assert result.exit_code == 2, out
    assert "Traceback" not in out
    return lines_of(result)


def rerun_lines(result):
    return lines_under(lines_of(result), RERUN_UNCAPPED_LEAD_IN)


def sole_rerun(result):
    """The one ``to run this pull without the cap`` line, and its command."""
    found = rerun_lines(result)
    assert len(found) == 1, "\n".join(lines_of(result))
    argv = recovery_argv(found[0])
    assert argv is not None
    return found[0], argv


def no_capped_resume(lines):
    assert not any(line.startswith(f"{RESUME}: ") for line in lines), "\n".join(lines)
    assert not any("--max-rate" in line for line in lines if "llm-preserver pull " in line)


def test_a_declared_over_limit_file_refuses_the_capped_pull_before_any_download(
    tmp_path, monkeypatch
):
    archive = fresh(tmp_path, "capped")
    client, result = run_capped(archive, monkeypatch, {BIG: OVER}, *ONLY_BIG_YES)

    refused(result)
    assert client.download_calls == []
    assert gguf_files_under(archive) == []


def test_the_refusal_names_the_file_and_its_size(tmp_path, monkeypatch):
    _client, result = run_capped(fresh(tmp_path, "a"), monkeypatch, {BIG: OVER}, *ONLY_BIG_YES)

    refused(result)
    assert over_limit_mentions(result, BIG, OVER), click.unstyle(result.output)


def test_the_refusal_message_points_at_the_one_command_below(tmp_path, monkeypatch):
    _client, result = run_capped(fresh(tmp_path, "m"), monkeypatch, {BIG: OVER}, *ONLY_BIG_YES)

    lines = refused(result)
    errors = [line for line in lines if line.startswith("error [user input]: ")]
    assert len(errors) == 1, "\n".join(lines)
    assert errors[0].endswith(REFUSAL_TAIL), errors[0]


def test_the_refusal_ends_with_the_capped_shape_uncapped_and_nothing_after_it(
    tmp_path, monkeypatch
):
    archive = fresh(tmp_path, "capped")
    _client, result = run_capped(archive, monkeypatch, {BIG: OVER}, *ONLY_BIG_YES)

    lines = refused(result)
    line, argv = sole_rerun(result)
    assert lines[-1] == line
    assert_uncapped_rerun(argv, repo_id=REPO_ID, archive=archive, include=TYPED_BIG)
    assert recovery_lines(result, BIG) == []  # not 0028's per-file command
    no_capped_resume(lines)


def test_the_refusal_comes_before_the_size_confirmation(tmp_path, monkeypatch):
    """Without --yes, the at-limit control is asked (and declines); the over-limit run is not."""
    _a, at_limit = run_capped(fresh(tmp_path, "at"), monkeypatch, {BIG: LIMIT}, *ONLY_BIG)
    _b, over = run_capped(fresh(tmp_path, "over"), monkeypatch, {BIG: OVER}, *ONLY_BIG)

    assert SIZE_QUESTION in click.unstyle(at_limit.output)
    assert at_limit.exit_code == 2, click.unstyle(at_limit.output)  # stdin cannot answer
    refused(over)
    assert SIZE_QUESTION not in click.unstyle(over.output)


def test_an_uncapped_pull_of_the_same_repo_proceeds_to_download(tmp_path, monkeypatch):
    plain_client, plain = run_uncapped(
        fresh(tmp_path, "plain"), monkeypatch, {BIG: OVER}, *ONLY_BIG_YES
    )
    capped_client, capped = run_capped(
        fresh(tmp_path, "capped"), monkeypatch, {BIG: OVER}, *ONLY_BIG_YES
    )

    assert plain.exit_code == 130, click.unstyle(plain.output)  # the Ctrl-C at download 1
    assert plain_client.download_calls != []
    assert rerun_lines(plain) == []
    refused(capped)
    assert capped_client.download_calls == []


def test_a_file_at_exactly_the_limit_is_not_refused(tmp_path, monkeypatch):
    """The client refuses ``expected_size > MAX_HTTP_DOWNLOAD_SIZE``: only one byte over refuses."""
    at = fresh(tmp_path, "at")
    at_client, at_limit = run_capped(at, monkeypatch, {BIG: LIMIT}, *ONLY_BIG_YES)
    over_archive = fresh(tmp_path, "over")
    _over_client, over = run_capped(over_archive, monkeypatch, {BIG: OVER}, *ONLY_BIG_YES)

    assert at_limit.exit_code == 130, click.unstyle(at_limit.output)
    assert at_client.download_calls != []
    assert rerun_lines(at_limit) == []
    refused(over)


def test_a_file_without_a_declared_size_is_not_refused_at_planning(tmp_path, monkeypatch):
    und = fresh(tmp_path, "u")
    und_client, undeclared = run_capped(und, monkeypatch, {BIG: None}, *ONLY_BIG_YES)
    decl = fresh(tmp_path, "d")
    _decl_client, declared = run_capped(decl, monkeypatch, {BIG: OVER}, *ONLY_BIG_YES)

    assert undeclared.exit_code == 130, click.unstyle(undeclared.output)
    assert und_client.download_calls != []
    refused(declared)


def test_several_over_limit_files_share_one_command_replaying_the_typed_patterns(
    tmp_path, monkeypatch
):
    """Both weights over the limit leave only the README: refused, with ONE command."""
    archive = fresh(tmp_path, "capped")
    sizes = {SMALL: OVER + 7, BIG: OVER}
    _client, result = run_capped(archive, monkeypatch, sizes, *SELECT)

    lines = refused(result)
    for hub_path, size in sizes.items():
        assert over_limit_mentions(result, hub_path, size), "\n".join(lines)
        assert recovery_lines(result, hub_path) == [], "\n".join(lines)
    _line, argv = sole_rerun(result)
    assert_uncapped_rerun(argv, repo_id=REPO_ID, archive=archive, include=list(PATTERNS[1::2]))


def test_a_flag_cap_prefixes_the_command_with_env_u(tmp_path, monkeypatch):
    _client, result = run_capped(fresh(tmp_path, "capped"), monkeypatch, {BIG: OVER}, *ONLY_BIG_YES)

    refused(result)
    _line, argv = sole_rerun(result)
    assert argv[:3] == ["env", "-u", ENV_NAME], argv


def test_an_env_cap_prints_the_env_u_command_and_no_capped_resume(tmp_path, monkeypatch):
    monkeypatch.setenv(ENV_NAME, RATE_TEXT)
    archive = fresh(tmp_path, "env")
    _client, result = run_uncapped(archive, monkeypatch, {BIG: OVER}, *ONLY_BIG_YES)

    lines = refused(result)
    _line, argv = sole_rerun(result)
    assert_uncapped_rerun(argv, repo_id=REPO_ID, archive=archive, include=TYPED_BIG)
    no_capped_resume(lines)


def test_a_revision_pinned_refusal_pins_the_command(tmp_path, monkeypatch):
    archive = fresh(tmp_path, "pinned")
    _c, result = run_capped(
        archive, monkeypatch, {BIG: OVER}, *ONLY_BIG_YES, "--revision", FULL_COMMIT_HASH
    )

    refused(result)
    _line, argv = sole_rerun(result)
    assert_uncapped_rerun(
        argv, repo_id=REPO_ID, archive=archive, include=TYPED_BIG, revision=FULL_COMMIT_HASH
    )


def test_an_odd_name_is_named_and_the_command_replays_the_typed_pattern(tmp_path, monkeypatch):
    archive = fresh(tmp_path, "odd")
    _client, result = run_capped(archive, monkeypatch, {ODD: OVER}, *ONLY_BIG_YES, big=ODD)

    refused(result)
    assert over_limit_mentions(result, ODD, OVER), click.unstyle(result.output)
    line, argv = sole_rerun(result)
    assert line.endswith(" --include '*Q8_0*'"), line
    assert "[[]" not in line  # a typed pattern, not an escaped hub path
    assert_uncapped_rerun(argv, repo_id=REPO_ID, archive=archive, include=TYPED_BIG)


def test_a_whole_repo_refusal_replays_whole_repo(tmp_path, monkeypatch):
    archive = fresh(tmp_path, "snapshot")
    every_weight = {SMALL: OVER, BIG: OVER, "tiny-chat-Q6_K.gguf": OVER}
    _client, result = run_capped(archive, monkeypatch, every_weight, "--whole-repo", "--yes")

    lines = refused(result)
    line, argv = sole_rerun(result)
    assert lines[-1] == line
    assert_uncapped_rerun(argv, repo_id=REPO_ID, archive=archive, select_all=True)


# --- --plan reports the same, and does not fail -----------------------------


def test_a_capped_plan_reports_the_file_and_the_one_command_and_exits_zero(tmp_path, monkeypatch):
    archive = fresh(tmp_path, "plan")
    client, result = run_capped(archive, monkeypatch, {BIG: OVER}, "--plan", *ONLY_BIG)

    lines = lines_of(result)
    assert result.exit_code == 0, click.unstyle(result.output)
    assert client.download_calls == []
    assert over_limit_mentions(result, BIG, OVER), click.unstyle(result.output)
    refusal = "so the capped pull would be refused before downloading anything"
    assert any(line.startswith("warning: ") and refusal in line for line in lines)
    line, argv = sole_rerun(result)
    assert lines[-1] == line
    assert line in click.unstyle(result.stdout)
    assert_uncapped_rerun(argv, repo_id=REPO_ID, archive=archive, include=TYPED_BIG)
    no_capped_resume(lines)
    assert deferred_command_lines(lines, PLAN_DEFERRED_LEAD_IN) == []


def test_an_uncapped_plan_reports_no_over_limit_file(tmp_path, monkeypatch):
    """Differential: uncapped, nothing is deferred or refused; capped, BIG is deferred."""
    _a, plain = run_uncapped(
        fresh(tmp_path, "plain"), monkeypatch, {BIG: OVER}, "--plan", *PATTERNS
    )
    _b, capped = run_capped(
        fresh(tmp_path, "capped"), monkeypatch, {BIG: OVER}, "--plan", *PATTERNS
    )

    assert plain.exit_code == capped.exit_code == 0, click.unstyle(plain.output)
    for lead_in in (DEFERRED_LEAD_IN, PLAN_DEFERRED_LEAD_IN):
        assert deferred_command_lines(lines_of(plain), lead_in) == []
    assert rerun_lines(plain) == rerun_lines(capped) == []
    planned = deferred_command_lines(lines_of(capped), PLAN_DEFERRED_LEAD_IN)
    assert len(planned) == 1, click.unstyle(capped.output)
