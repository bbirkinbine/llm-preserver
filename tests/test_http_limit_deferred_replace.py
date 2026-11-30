"""Spec 0029 criteria 4 and 9: a capped pull's ``--replace`` patterns ride in its follow-up.

The uncapped command is the capped pull's own shape (review round,
2026-11-30), so the ``--replace`` patterns the human typed are replayed
verbatim, exactly as in the capped re-run line. A follow-up that dropped
them would stop at the spec 0027 changed-file stop the capped pull was
told to get past. ``README.md`` is the pattern because it is always
selected (``require_replace_patterns_match`` needs a selected match),
and an empty archive makes it a no-op replacement, which is all the
replay needs.
"""

import shutil

import click
import pytest
from fake_hub import FULL_COMMIT_HASH
from http_limit_shapes import (
    RERUN_CAPPED_LEAD_IN,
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
    ONLY_BIG_YES,
    OVER,
    README,
    ROOMY_DISK,
    SELECT,
    fresh,
    run_capped,
)
from max_rate_cli_shapes import clear_env, lines_of
from progress_cli_shapes import REPO_ID

REPLACE = ("--replace", README)


@pytest.fixture(autouse=True)
def _no_inherited_cap_and_room_on_disk(monkeypatch):
    clear_env(monkeypatch)
    monkeypatch.setattr(shutil, "disk_usage", lambda path: ROOMY_DISK)


def sole_argv(lines, found):
    assert len(found) == 1, "\n".join(lines)
    argv = recovery_argv(found[0])
    assert argv is not None
    return argv


def test_the_deferred_follow_up_replays_the_replace_pattern(tmp_path, monkeypatch):
    archive = fresh(tmp_path, "capped")
    _client, result = run_capped(
        archive, monkeypatch, {BIG: OVER}, *SELECT, *REPLACE, download_error=None
    )

    lines = lines_of(result)
    assert result.exit_code == 0, click.unstyle(result.output)
    argv = sole_argv(lines, deferred_command_lines(lines))
    assert_uncapped_rerun(
        revision=FULL_COMMIT_HASH,
        argv=argv,
        repo_id=REPO_ID,
        archive=archive,
        include=["*Q4_K_M*", "*Q8_0*"],
        pairs=(REPLACE,),
    )


def test_the_follow_up_and_the_capped_rerun_carry_the_same_replace(tmp_path, monkeypatch):
    archive = fresh(tmp_path, "capped")
    _client, result = run_capped(
        archive, monkeypatch, {BIG: OVER}, *SELECT, *REPLACE, download_error=None
    )

    lines = lines_of(result)
    uncapped = sole_argv(lines, deferred_command_lines(lines))
    capped = sole_argv(lines, lines_under(lines, RERUN_CAPPED_LEAD_IN))
    # The follow-up is pinned to the archived commit (review round 2); the capped re-run is not.
    assert without_revision(uncapped[3:], FULL_COMMIT_HASH) == without_rate(capped)


def test_the_docs_only_refusal_replays_the_replace_pattern(tmp_path, monkeypatch):
    archive = fresh(tmp_path, "refused")
    _client, result = run_capped(archive, monkeypatch, {BIG: OVER}, *ONLY_BIG_YES, *REPLACE)

    lines = lines_of(result)
    assert result.exit_code == 2, click.unstyle(result.output)
    argv = sole_argv(lines, lines_under(lines, RERUN_UNCAPPED_LEAD_IN))
    assert_uncapped_rerun(
        argv, repo_id=REPO_ID, archive=archive, include=["*Q8_0*"], pairs=(REPLACE,)
    )
