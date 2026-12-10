"""Spec 0029 criteria 4 and 9: the one uncapped command is the capped pull's own shape.

``compose_uncapped_rerun`` takes ``compose_resume_hint``'s shape
arguments minus ``max_rate`` and composes ``env -u
LLM_PRESERVER_MAX_RATE`` plus the same direct ``pull``: the patterns as
typed (or ``--whole-repo``), every replayed flag, ``--revision`` only
when given, never ``--max-rate``. Everything else the selection holds is
archived by the time it runs, so only the deferred files transfer, into
the same artifact (review round, 2026-11-30). Spec 0028's per-file
``compose_uncapped_recovery`` stays, byte-identical, for the
undeclared-size transfer-time stop. ``compose_resume_hint`` takes a
``lead_in`` for the "to re-run this pull capped" line.

The new names are imported inside each test, so a missing one fails the
test that needs it rather than collection.
"""

import inspect
import shlex

import pytest
from http_limit_shapes import (
    DEFERRED_LEAD_IN,
    ENV_PREFIX,
    RERUN_CAPPED_LEAD_IN,
    RERUN_UNCAPPED_LEAD_IN,
    assert_uncapped_rerun,
    without_rate,
)

import llm_preserver.cli.resume_hint as resume_hint

REPO_ID = "alesha-pro/Hy4-flash-Uncensored-GGUF"
SHA = "b" * 40
SHAPES = {
    "patterns": {"include": ["*Q3_K*", "*mmproj*"]},
    "whole-repo": {"select_all": True},
    "every flag": {
        "include": ["*Q3_K*"],
        "roles": ("chat", "vision"),
        "base_model": "tencent/Hy4-flash",
        "refresh_docs": True,
        "replace": ["chat_template.jinja"],
        "hf_logging": True,
        "progress": True,
        "revision": SHA,
    },
}


def compose(*args, **kwargs):
    from llm_preserver.cli.resume_hint import compose_uncapped_rerun

    return compose_uncapped_rerun(*args, **kwargs)


def argv_of(line, lead_in=DEFERRED_LEAD_IN):
    assert line is not None
    assert line.startswith(f"{lead_in}: "), line
    return shlex.split(line[len(lead_in) + 2 :])


def test_the_exported_lead_ins_match_the_output_contract():
    from llm_preserver.cli.resume_hint import DEFERRED_LEAD_IN as deferred
    from llm_preserver.cli.resume_hint import RERUN_CAPPED_LEAD_IN as rerun

    assert deferred == DEFERRED_LEAD_IN
    assert rerun == RERUN_CAPPED_LEAD_IN


def test_the_per_file_deferred_composer_is_gone():
    assert not hasattr(resume_hint, "compose_deferred_recovery")
    assert not hasattr(resume_hint, "SEVERAL_UNCAPPED_LEAD_IN")


def test_the_command_replays_the_typed_patterns_after_env_u(tmp_path):
    line = compose(REPO_ID, tmp_path, include=["*Q3_K*", "*mmproj*"])

    assert line == (
        f"{DEFERRED_LEAD_IN}: env -u LLM_PRESERVER_MAX_RATE llm-preserver pull {REPO_ID} "
        f"{tmp_path.resolve()} --include '*Q3_K*' --include '*mmproj*'"
    )


@pytest.mark.parametrize("shape", list(SHAPES), ids=list(SHAPES))
def test_the_command_is_the_capped_resume_hint_minus_the_rate_pair(tmp_path, shape):
    kwargs = SHAPES[shape]
    capped = resume_hint.compose_resume_hint(REPO_ID, tmp_path, max_rate="20M", **kwargs)

    uncapped = argv_of(compose(REPO_ID, tmp_path, **kwargs))

    assert uncapped[:3] == ENV_PREFIX
    assert uncapped[3:] == without_rate(shlex.split(capped.split(": ", 1)[1]))


def test_its_shape_arguments_are_the_resume_hints_minus_max_rate():
    from llm_preserver.cli.resume_hint import compose_uncapped_rerun

    rerun = set(inspect.signature(compose_uncapped_rerun).parameters)
    resume = set(inspect.signature(resume_hint.compose_resume_hint).parameters)

    assert rerun == resume - {"max_rate"}
    assert inspect.signature(compose_uncapped_rerun).parameters["lead_in"].default == (
        DEFERRED_LEAD_IN
    )


def test_the_command_never_carries_max_rate(tmp_path):
    argv = argv_of(compose(REPO_ID, tmp_path, **SHAPES["every flag"]))

    assert "--max-rate" not in argv


def test_a_snapshot_replays_whole_repo_not_include(tmp_path):
    argv = argv_of(compose(REPO_ID, tmp_path, select_all=True))

    assert_uncapped_rerun(argv, repo_id=REPO_ID, archive=tmp_path, select_all=True)
    assert argv[7:] == ["--whole-repo"]


def test_revision_rides_only_when_given(tmp_path):
    pinned = argv_of(compose(REPO_ID, tmp_path, include=["*Q3_K*"], revision=SHA))
    unpinned = argv_of(compose(REPO_ID, tmp_path, include=["*Q3_K*"]))

    assert_uncapped_rerun(
        pinned, repo_id=REPO_ID, archive=tmp_path, include=["*Q3_K*"], revision=SHA
    )
    assert_uncapped_rerun(unpinned, repo_id=REPO_ID, archive=tmp_path, include=["*Q3_K*"])


def test_a_revision_that_is_not_a_full_commit_composes_nothing(tmp_path):
    assert compose(REPO_ID, tmp_path, include=["*Q3_K*"], revision="main") is None


def test_no_command_for_a_repo_id_that_fails_validation(tmp_path):
    assert compose("--yes", tmp_path, include=["*Q3_K*"]) is None


def test_a_relative_archive_prints_resolved(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)

    argv = argv_of(compose(REPO_ID, tmp_path.joinpath("a").relative_to(tmp_path), include=["x"]))

    assert argv[4:7] == ["pull", REPO_ID, str((tmp_path / "a").resolve())]


def test_a_custom_lead_in_replaces_the_default(tmp_path):
    default = compose(REPO_ID, tmp_path, include=["*Q3_K*"])
    custom = compose(REPO_ID, tmp_path, include=["*Q3_K*"], lead_in=RERUN_UNCAPPED_LEAD_IN)

    assert custom is not None and default is not None
    assert custom.startswith(f"{RERUN_UNCAPPED_LEAD_IN}: env -u LLM_PRESERVER_MAX_RATE ")
    assert argv_of(custom, RERUN_UNCAPPED_LEAD_IN) == argv_of(default)


def test_the_0028_per_file_recovery_is_byte_identical(tmp_path):
    """Criterion 10: the undeclared-size stop keeps its 0028 line exactly."""
    path = "IQ2_XXS/model[1].gguf"

    assert resume_hint.compose_uncapped_recovery(REPO_ID, tmp_path, hub_path=path) == (
        "to pull just this file without the cap: env -u LLM_PRESERVER_MAX_RATE llm-preserver pull "
        f"{REPO_ID} {tmp_path.resolve()} --include 'IQ2_XXS/model[[]1].gguf'"
    )
    assert resume_hint.compose_uncapped_recovery(
        REPO_ID, tmp_path, hub_path=path, revision=SHA
    ) == (
        "to pull just this file without the cap: env -u LLM_PRESERVER_MAX_RATE llm-preserver pull "
        f"{REPO_ID} {tmp_path.resolve()} --revision {SHA} --include 'IQ2_XXS/model[[]1].gguf'"
    )


# --- compose_resume_hint(lead_in=...) ----------------------------------------


def test_the_resume_hint_takes_a_lead_in_and_keeps_its_command(tmp_path):
    shape = {"include": ["*Q3_K*"], "max_rate": "20M", "revision": SHA}
    default = resume_hint.compose_resume_hint(REPO_ID, tmp_path, **shape)
    rerun = resume_hint.compose_resume_hint(
        REPO_ID, tmp_path, lead_in=RERUN_CAPPED_LEAD_IN, **shape
    )

    assert default is not None and rerun is not None
    assert default.startswith(f"{resume_hint.RESUME_HINT_LEAD_IN}: ")
    assert rerun.startswith(f"{RERUN_CAPPED_LEAD_IN}: ")
    assert rerun.split(": ", 1)[1] == default.split(": ", 1)[1]
    assert "--max-rate 20M" in rerun


def test_the_resume_hint_lead_in_defaults_to_the_0007_text():
    parameters = inspect.signature(resume_hint.compose_resume_hint).parameters

    assert parameters["lead_in"].default == resume_hint.RESUME_HINT_LEAD_IN
