"""Spec 0029 criteria 4, 5, 7 and 8: the lines a capped pull that deferred files ends with.

Success path, in order: the pull's final line; ``WARNING: deferred N
file(s) (<size>) over the plain-HTTP limit; ...``; the re-run command
(``to re-run this pull capped: ...``, ``--max-rate`` written as a flag
even when the cap came from ``LLM_PRESERVER_MAX_RATE``); and, last, the
one uncapped command: the capped pull's own shape (its typed patterns
or ``--whole-repo`` and every replayed flag) without ``--max-rate``,
prefixed ``env -u`` (review round, 2026-11-30; ``http_limit_shapes``).
Only the success path prints the deferred command: an interrupted,
failed or declined capped pull prints what it prints today, because
pasting the uncapped command while capped files sit in staging would
clear them. A capped re-pull with only deferred files left is a no-op
that still names them (criterion 7), and so is a metadata-only run.
"""

import re
import shutil

import click
import pytest
from fake_hub import FULL_COMMIT_HASH
from http_limit_shapes import (
    DEFERRED_LEAD_IN,
    RERUN_CAPPED_LEAD_IN,
    assert_uncapped_rerun,
    deferred_command_lines,
    recovery_argv,
    without_rate,
    without_revision,
)
from http_limit_sized_hub import (
    BIG,
    ODD,
    OVER,
    ROOMY_DISK,
    SELECT,
    SizedHub,
    fresh,
    model_dir_of,
    resume_line_with_cap,
    run_capped,
    run_uncapped,
)
from max_rate_cli_shapes import (
    ENV_NAME,
    RATE_TEXT,
    clear_env,
    install_recorder,
    lines_of,
    pull,
)
from progress_cli_shapes import REPO_ID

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


def completed(tmp_path, monkeypatch, *args, name="capped", **hub):
    archive = fresh(tmp_path, name)
    client, result = run_capped(
        archive, monkeypatch, {BIG: OVER}, *args, download_error=None, **hub
    )
    assert result.exit_code == 0, click.unstyle(result.output)
    return archive, client, lines_of(result)


def deferred_argv(lines):
    found = deferred_command_lines(lines)
    assert len(found) == 1, "\n".join(lines)
    argv = recovery_argv(found[0])
    assert argv is not None
    return argv


def test_the_last_four_lines_are_final_warning_rerun_deferred(tmp_path, monkeypatch):
    archive, _client, lines = completed(tmp_path, monkeypatch, *SELECT)

    final, warning, rerun, deferred = lines[-4:]
    assert final == f"pulled {REPO_ID} into {model_dir_of(archive)}", final
    assert END_WARNING.match(warning), warning
    resume_line_with_cap(rerun, RERUN_CAPPED_LEAD_IN)
    assert deferred.startswith(f"{DEFERRED_LEAD_IN}: env -u {ENV_NAME} llm-preserver pull ")


def test_the_rerun_command_is_the_same_capped_pull(tmp_path, monkeypatch):
    archive, _client, lines = completed(tmp_path, monkeypatch, *SELECT)

    argv = resume_line_with_cap(lines[-2], RERUN_CAPPED_LEAD_IN)
    assert argv[:4] == ["llm-preserver", "pull", REPO_ID, str(archive.resolve())], argv
    includes = [argv[i + 1] for i, tok in enumerate(argv) if tok == "--include"]
    assert includes == ["*Q4_K_M*", "*Q8_0*"], argv
    assert "--yes" not in argv


def test_the_deferred_command_is_the_capped_shape_without_the_cap(tmp_path, monkeypatch):
    archive, _client, lines = completed(tmp_path, monkeypatch, *SELECT)

    assert lines[-1] == (
        f"{DEFERRED_LEAD_IN}: env -u {ENV_NAME} llm-preserver pull {REPO_ID} "
        f"{archive.resolve()} --revision {FULL_COMMIT_HASH} --include '*Q4_K_M*' --include '*Q8_0*'"
    )
    rerun = resume_line_with_cap(lines[-2], RERUN_CAPPED_LEAD_IN)
    assert without_revision(deferred_argv(lines)[3:], FULL_COMMIT_HASH) == without_rate(rerun)


def test_an_env_supplied_cap_reruns_with_the_flag_and_defers_with_env_u(tmp_path, monkeypatch):
    monkeypatch.setenv(ENV_NAME, RATE_TEXT)
    archive = fresh(tmp_path, "env")
    _client, result = run_uncapped(archive, monkeypatch, {BIG: OVER}, *SELECT, download_error=None)

    lines = lines_of(result)
    assert result.exit_code == 0, click.unstyle(result.output)
    resume_line_with_cap(lines[-2], RERUN_CAPPED_LEAD_IN)
    assert_uncapped_rerun(
        revision=FULL_COMMIT_HASH,
        argv=deferred_argv(lines),
        repo_id=REPO_ID,
        archive=archive,
        include=TYPED,
    )
    assert lines[-1] == deferred_command_lines(lines)[0]


def test_the_follow_up_replays_patterns_not_escaped_hub_paths(tmp_path, monkeypatch):
    archive = fresh(tmp_path, "odd")
    client = SizedHub({ODD: OVER}, big=ODD, download_error=None)
    install_recorder(monkeypatch, client)
    result = pull(archive, "--max-rate", RATE_TEXT, *SELECT)

    lines = lines_of(result)
    assert result.exit_code == 0, click.unstyle(result.output)
    assert lines[-1].endswith(" --include '*Q4_K_M*' --include '*Q8_0*'"), lines[-1]
    assert "[[]" not in lines[-1]
    assert_uncapped_rerun(
        revision=FULL_COMMIT_HASH,
        argv=deferred_argv(lines),
        repo_id=REPO_ID,
        archive=archive,
        include=TYPED,
    )


def test_the_follow_up_replays_the_role(tmp_path, monkeypatch):
    archive, _c, lines = completed(tmp_path, monkeypatch, *SELECT, "--role", "chat")

    assert_uncapped_rerun(
        revision=FULL_COMMIT_HASH,
        argv=deferred_argv(lines),
        repo_id=REPO_ID,
        archive=archive,
        include=TYPED,
        pairs=(("--role", "chat"),),
    )


def test_a_revision_pinned_pull_pins_the_deferred_command(tmp_path, monkeypatch):
    archive, _c, pinned = completed(
        tmp_path, monkeypatch, *SELECT, "--revision", FULL_COMMIT_HASH, name="pinned"
    )

    assert_uncapped_rerun(
        deferred_argv(pinned),
        repo_id=REPO_ID,
        archive=archive,
        include=TYPED,
        revision=FULL_COMMIT_HASH,
    )


def test_an_unpinned_pull_pins_the_deferred_command_to_the_recorded_commit(tmp_path, monkeypatch):
    """Review round 2: pinned, an upstream re-upload cannot dead-end the follow-up."""
    _archive, _c, lines = completed(tmp_path, monkeypatch, *SELECT)

    argv = deferred_argv(lines)
    assert argv[argv.index("--revision") + 1] == FULL_COMMIT_HASH


def test_a_whole_repo_capped_pull_defers_with_a_whole_repo_follow_up(tmp_path, monkeypatch):
    archive, client, lines = completed(tmp_path, monkeypatch, "--whole-repo", "--yes")

    assert BIG not in client.download_calls
    argv = deferred_argv(lines)
    assert_uncapped_rerun(
        revision=FULL_COMMIT_HASH, argv=argv, repo_id=REPO_ID, archive=archive, select_all=True
    )
    rerun = resume_line_with_cap(lines[-2], RERUN_CAPPED_LEAD_IN)
    assert "--whole-repo" in rerun


# --- criterion 7: a no-op still defers ---------------------------------------


def archive_small(tmp_path, monkeypatch, name):
    archive = fresh(tmp_path, name)
    _c, result = run_uncapped(
        archive, monkeypatch, {}, "--include", "*Q4_K_M*", "--yes", download_error=None
    )
    assert result.exit_code == 0, click.unstyle(result.output)
    return archive


def test_a_deferred_only_re_pull_is_a_no_op_that_names_the_deferred_files(tmp_path, monkeypatch):
    archive = archive_small(tmp_path, monkeypatch, "held")
    client, result = run_capped(archive, monkeypatch, {BIG: OVER}, *SELECT, download_error=None)

    lines = lines_of(result)
    assert result.exit_code == 0, click.unstyle(result.output)
    assert client.download_calls == []
    final, warning, deferred = lines[-3:]
    assert final == (
        f"{REPO_ID} has nothing to pull under the cap; 1 deferred file is not archived yet "
        f"in {model_dir_of(archive)}"
    )
    assert END_WARNING.match(warning), warning
    assert_uncapped_rerun(
        revision=FULL_COMMIT_HASH,
        argv=deferred_argv(lines),
        repo_id=REPO_ID,
        archive=archive,
        include=TYPED,
    )
    assert deferred == deferred_command_lines(lines)[0]
    assert not any(line.startswith(f"{RERUN_CAPPED_LEAD_IN}: ") for line in lines)
    out = click.unstyle(result.output)
    assert "nothing new to pull" not in out
    assert "every selected file is already archived" not in out
    assert "nothing to pull under the cap: every other selected file is already archived" in out


def test_a_metadata_only_capped_re_pull_names_the_deferred_file_not_archived(tmp_path, monkeypatch):
    archive = archive_small(tmp_path, monkeypatch, "meta")
    client, result = run_capped(
        archive, monkeypatch, {BIG: OVER}, *SELECT, "--role", "chat", download_error=None
    )

    lines = lines_of(result)
    assert result.exit_code == 0, click.unstyle(result.output)
    assert client.download_calls == []
    final, warning, deferred = lines[-3:]
    assert final == (
        f"{REPO_ID}: recorded the metadata you passed, no files pulled; "
        "1 deferred file is not archived yet"
    )
    assert END_WARNING.match(warning), warning
    assert deferred == deferred_command_lines(lines)[0]
    assert_uncapped_rerun(
        revision=FULL_COMMIT_HASH,
        argv=deferred_argv(lines),
        repo_id=REPO_ID,
        archive=archive,
        include=TYPED,
        pairs=(("--role", "chat"),),
    )
    assert not any(line.startswith(f"{RERUN_CAPPED_LEAD_IN}: ") for line in lines)
    assert "already archived" not in final
