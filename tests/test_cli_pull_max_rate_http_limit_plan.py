"""Spec 0028 criterion 11 (decided after the second review round): refuse at planning.

A capped pull whose to-download set holds a file with a *declared* size
over ``constants.MAX_HTTP_DOWNLOAD_SIZE`` is refused at exit 2 during
planning: after the advisories, before the size confirmation, before
any download call. The refusal names each such file and its size,
prints one uncapped recovery command per file (``http_limit_shapes``),
then the capped resume command as the final line. Nothing is staged, so
nothing is lost. Capped ``--plan`` reports the same files and commands
and exits 0.

Every refusal is paired with a run that is not refused: uncapped vs
capped, exactly at the limit vs one byte over, undeclared vs declared.
The fake's sizes and runners live in ``http_limit_sized_hub``.
"""

import shutil

import click
import pytest
from fake_hub import FULL_COMMIT_HASH
from http_limit_shapes import assert_uncapped_recovery, recovery_argv
from http_limit_sized_hub import (
    BIG,
    LIMIT,
    ODD,
    OVER,
    PATTERNS,
    ROOMY_DISK,
    SELECT,
    SMALL,
    fresh,
    gguf_files_under,
    over_limit_mentions,
    recovery_lines,
    resume_line_with_cap,
    run_capped,
    run_uncapped,
)
from max_rate_cli_shapes import ENV_NAME, RATE_TEXT, RESUME, clear_env, lines_of
from progress_cli_shapes import REPO_ID

# The tail of pull_model's size confirmation ("pull 3 of 3 files (... to download) from <repo>?").
SIZE_QUESTION = f"to download) from {REPO_ID}?"


@pytest.fixture(autouse=True)
def _no_inherited_cap_and_room_on_disk(monkeypatch):
    clear_env(monkeypatch)
    monkeypatch.setattr(shutil, "disk_usage", lambda path: ROOMY_DISK)


def refused(result):
    out = click.unstyle(result.output)
    assert result.exit_code == 2, out
    assert "Traceback" not in out
    return lines_of(result)


def sole_recovery(result, hub_path):
    found = recovery_lines(result, hub_path)
    assert len(found) == 1, f"one recovery for {hub_path}, got {found!r}:\n" + "\n".join(
        lines_of(result)
    )
    argv = recovery_argv(found[0])
    assert argv is not None
    return found[0], argv


def test_a_declared_over_limit_file_refuses_the_capped_pull_before_any_download(
    tmp_path, monkeypatch
):
    archive = fresh(tmp_path, "capped")
    client, result = run_capped(archive, monkeypatch, {BIG: OVER}, *SELECT)

    refused(result)
    assert client.download_calls == []
    assert gguf_files_under(archive) == []


def test_the_refusal_names_the_file_and_its_size(tmp_path, monkeypatch):
    _client, result = run_capped(fresh(tmp_path, "a"), monkeypatch, {BIG: OVER}, *SELECT)

    refused(result)
    assert over_limit_mentions(result, BIG, OVER), click.unstyle(result.output)
    assert over_limit_mentions(result, SMALL, OVER) == []


def test_the_refusal_prints_the_uncapped_recovery_then_the_capped_resume_last(
    tmp_path, monkeypatch
):
    archive = fresh(tmp_path, "capped")
    _client, result = run_capped(archive, monkeypatch, {BIG: OVER}, *SELECT)

    lines = refused(result)
    line, argv = sole_recovery(result, BIG)
    assert_uncapped_recovery(argv, repo_id=REPO_ID, archive=archive, hub_path=BIG)
    assert lines.index(line) < len(lines) - 1
    resume = resume_line_with_cap(lines[-1])
    assert resume[:4] == ["llm-preserver", "pull", REPO_ID, str(archive.resolve())], resume


def test_the_refusal_comes_before_the_size_confirmation(tmp_path, monkeypatch):
    """Without --yes, the at-limit control is asked (and declines); the over-limit run is not."""
    _a, at_limit = run_capped(fresh(tmp_path, "at"), monkeypatch, {BIG: LIMIT}, *PATTERNS)
    _b, over = run_capped(fresh(tmp_path, "over"), monkeypatch, {BIG: OVER}, *PATTERNS)

    assert SIZE_QUESTION in click.unstyle(at_limit.output)
    assert at_limit.exit_code == 2, click.unstyle(at_limit.output)  # stdin cannot answer
    refused(over)
    assert SIZE_QUESTION not in click.unstyle(over.output)


def test_an_uncapped_pull_of_the_same_repo_proceeds_to_download(tmp_path, monkeypatch):
    plain_client, plain = run_uncapped(fresh(tmp_path, "plain"), monkeypatch, {BIG: OVER}, *SELECT)
    capped_client, capped = run_capped(fresh(tmp_path, "capped"), monkeypatch, {BIG: OVER}, *SELECT)

    assert plain.exit_code == 130, click.unstyle(plain.output)  # the Ctrl-C at download 1
    assert plain_client.download_calls != []
    assert recovery_lines(plain, BIG) == []
    refused(capped)
    assert capped_client.download_calls == []


def test_a_file_at_exactly_the_limit_is_not_refused(tmp_path, monkeypatch):
    """The client refuses ``expected_size > MAX_HTTP_DOWNLOAD_SIZE``: only one byte over refuses."""
    at_client, at_limit = run_capped(fresh(tmp_path, "at"), monkeypatch, {BIG: LIMIT}, *SELECT)
    _over_client, over = run_capped(fresh(tmp_path, "over"), monkeypatch, {BIG: OVER}, *SELECT)

    assert at_limit.exit_code == 130, click.unstyle(at_limit.output)
    assert at_client.download_calls != []
    assert recovery_lines(at_limit, BIG) == []
    refused(over)


def test_a_file_without_a_declared_size_is_not_refused_at_planning(tmp_path, monkeypatch):
    und_client, undeclared = run_capped(fresh(tmp_path, "u"), monkeypatch, {BIG: None}, *SELECT)
    _decl_client, declared = run_capped(fresh(tmp_path, "d"), monkeypatch, {BIG: OVER}, *SELECT)

    assert undeclared.exit_code == 130, click.unstyle(undeclared.output)
    assert und_client.download_calls != []
    refused(declared)


def test_each_over_limit_file_gets_one_recovery_command(tmp_path, monkeypatch):
    archive = fresh(tmp_path, "capped")
    sizes = {SMALL: OVER + 7, BIG: OVER}
    _client, result = run_capped(archive, monkeypatch, sizes, *SELECT)

    lines = refused(result)
    for hub_path, size in sizes.items():
        assert over_limit_mentions(result, hub_path, size), "\n".join(lines)
        _line, argv = sole_recovery(result, hub_path)
        assert_uncapped_recovery(argv, repo_id=REPO_ID, archive=archive, hub_path=hub_path)
    resume_line_with_cap(lines[-1])


def test_a_flag_cap_prefixes_the_recovery_with_env_u(tmp_path, monkeypatch):
    archive = fresh(tmp_path, "capped")
    _client, result = run_capped(archive, monkeypatch, {BIG: OVER}, *SELECT)

    refused(result)
    _line, argv = sole_recovery(result, BIG)
    assert argv[:3] == ["env", "-u", ENV_NAME], argv


def test_an_env_cap_prefixes_the_recovery_and_the_resume_carries_it_as_a_flag(
    tmp_path, monkeypatch
):
    monkeypatch.setenv(ENV_NAME, RATE_TEXT)
    archive = fresh(tmp_path, "env")
    _client, result = run_uncapped(archive, monkeypatch, {BIG: OVER}, *SELECT)

    lines = refused(result)
    _line, argv = sole_recovery(result, BIG)
    assert_uncapped_recovery(argv, repo_id=REPO_ID, archive=archive, hub_path=BIG)
    resume_line_with_cap(lines[-1])


def test_a_revision_pinned_refusal_pins_both_commands(tmp_path, monkeypatch):
    archive = fresh(tmp_path, "pinned")
    _c, result = run_capped(
        archive, monkeypatch, {BIG: OVER}, *SELECT, "--revision", FULL_COMMIT_HASH
    )

    lines = refused(result)
    _line, argv = sole_recovery(result, BIG)
    assert_uncapped_recovery(
        argv, repo_id=REPO_ID, archive=archive, hub_path=BIG, revision=FULL_COMMIT_HASH
    )
    resume = resume_line_with_cap(lines[-1])
    assert resume[resume.index("--revision") + 1] == FULL_COMMIT_HASH, resume


def test_a_glob_metacharacter_in_the_name_is_escaped_in_the_recovery(tmp_path, monkeypatch):
    archive = fresh(tmp_path, "odd")
    _client, result = run_capped(archive, monkeypatch, {ODD: OVER}, *SELECT, big=ODD)

    refused(result)
    line, argv = sole_recovery(result, ODD)
    assert "'tiny-chat-Q8_0[[]1].gguf'" in line
    assert_uncapped_recovery(argv, repo_id=REPO_ID, archive=archive, hub_path=ODD)


# --- --plan reports the same, and does not fail -----------------------------


def test_a_capped_plan_reports_the_file_and_both_commands_and_exits_zero(tmp_path, monkeypatch):
    archive = fresh(tmp_path, "plan")
    client, result = run_capped(archive, monkeypatch, {BIG: OVER}, "--plan", *PATTERNS)

    assert result.exit_code == 0, click.unstyle(result.output)
    assert client.download_calls == []
    assert over_limit_mentions(result, BIG, OVER), click.unstyle(result.output)
    _line, argv = sole_recovery(result, BIG)
    assert_uncapped_recovery(argv, repo_id=REPO_ID, archive=archive, hub_path=BIG)
    resumes = [line for line in lines_of(result) if line.startswith(f"{RESUME}: ")]
    assert len(resumes) == 1, click.unstyle(result.output)
    resume_line_with_cap(resumes[0])


def test_an_uncapped_plan_reports_no_over_limit_file(tmp_path, monkeypatch):
    _a, plain = run_uncapped(
        fresh(tmp_path, "plain"), monkeypatch, {BIG: OVER}, "--plan", *PATTERNS
    )
    _b, capped = run_capped(
        fresh(tmp_path, "capped"), monkeypatch, {BIG: OVER}, "--plan", *PATTERNS
    )

    assert plain.exit_code == capped.exit_code == 0, click.unstyle(plain.output)
    assert recovery_lines(plain, BIG) == []
    assert len(recovery_lines(capped, BIG)) == 1, click.unstyle(capped.output)
