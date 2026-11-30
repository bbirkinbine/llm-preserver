"""Spec 0028: ``pull --max-rate`` and ``LLM_PRESERVER_MAX_RATE`` through the CLI.

Criteria 2 and 3 (parsing and source precedence at the CLI, refused at
exit 2 before any archive check or client build), the client seam
(``HubClient()`` uncapped, ``HubClient(max_rate=...)`` capped), criterion
4's one INFO line, and criterion 5's uncapped differential. Absence
checks are always paired with a run where the same setup shows the
thing, so none of them passes with the feature deleted.

Harness: ``max_rate_cli_shapes`` over ``progress_cli_shapes``'
``HookedHub``; archives live in ``tmp_path``.
"""

import click
import pytest
from max_rate_cli_shapes import (
    ENV_NAME,
    RATE_TEXT,
    TYPED,
    cap_info_lines,
    clear_env,
    install_recorder,
    lines_of,
    max_rate,
    pull,
    sole,
    sole_cap_line,
)
from progress_cli_shapes import Q4_NAME, HookedHub, new_archive, runner

from llm_preserver.cli import app

ACCEPTED_FORMS = "K, M, or G"


@pytest.fixture(autouse=True)
def _no_inherited_cap(monkeypatch):
    clear_env(monkeypatch)


def built_with(recorder):
    """The one client build: its positional and keyword arguments."""
    assert len(recorder.calls) == 1, recorder.calls
    return recorder.calls[0]


# --- the flag exists -------------------------------------------------------


def test_pull_help_lists_the_flag_and_names_the_env_var():
    result = runner.invoke(app, ["pull", "--help"])

    out = click.unstyle(result.output)
    assert result.exit_code == 0
    assert "--max-rate" in out
    assert ENV_NAME in out


# --- refusals: exit 2, named source, before the archive check ---------------


@pytest.mark.parametrize("value", ["20", "0M", "-5M", "20X", "M", "twenty"])
def test_an_invalid_flag_is_refused_at_exit_2_naming_the_flag(tmp_path, monkeypatch, value):
    recorder = install_recorder(monkeypatch, HookedHub())

    # No archive exists here: a refusal at exit 2 (not the archive's
    # exit 1) proves the rate is checked first, as --revision is.
    result = pull(tmp_path / "no-archive", f"--max-rate={value}", *TYPED)

    out = click.unstyle(result.output)
    assert result.exit_code == 2, out
    assert "No such option" not in out  # the flag exists; this is the refusal
    assert "--max-rate" in out
    assert ACCEPTED_FORMS in out
    assert "Traceback" not in out
    assert recorder.calls == []  # no client built


def test_an_invalid_env_value_is_refused_at_exit_2_naming_the_variable(tmp_path, monkeypatch):
    recorder = install_recorder(monkeypatch, HookedHub())
    monkeypatch.setenv(ENV_NAME, "20")

    result = pull(tmp_path / "no-archive", *TYPED)

    out = click.unstyle(result.output)
    assert result.exit_code == 2, out
    assert ENV_NAME in out
    assert ACCEPTED_FORMS in out
    assert "Traceback" not in out
    assert recorder.calls == []


# --- the client seam --------------------------------------------------------


def test_the_flag_builds_the_client_with_the_parsed_cap(tmp_path, monkeypatch):
    recorder = install_recorder(monkeypatch, HookedHub())

    result = pull(new_archive(tmp_path), "--max-rate", RATE_TEXT, *TYPED)

    assert result.exit_code == 0, click.unstyle(result.output)
    assert built_with(recorder) == ((), {"max_rate": max_rate()})


def test_the_env_var_builds_the_client_with_the_parsed_cap(tmp_path, monkeypatch):
    recorder = install_recorder(monkeypatch, HookedHub())
    monkeypatch.setenv(ENV_NAME, "20m")  # lowercase is accepted, canonicalized

    result = pull(new_archive(tmp_path), *TYPED)

    assert result.exit_code == 0, click.unstyle(result.output)
    assert built_with(recorder) == ((), {"max_rate": max_rate()})


def test_the_flag_beats_the_env_var(tmp_path, monkeypatch):
    recorder = install_recorder(monkeypatch, HookedHub())
    monkeypatch.setenv(ENV_NAME, "5M")

    result = pull(new_archive(tmp_path), "--max-rate", RATE_TEXT, *TYPED)

    assert result.exit_code == 0, click.unstyle(result.output)
    assert built_with(recorder) == ((), {"max_rate": max_rate()})


def test_a_given_flag_means_an_invalid_env_value_is_never_read(tmp_path, monkeypatch):
    recorder = install_recorder(monkeypatch, HookedHub())
    monkeypatch.setenv(ENV_NAME, "garbage")

    result = pull(new_archive(tmp_path), "--max-rate", RATE_TEXT, *TYPED)

    assert result.exit_code == 0, click.unstyle(result.output)
    assert built_with(recorder) == ((), {"max_rate": max_rate()})


@pytest.mark.parametrize("env", [None, "", "   "], ids=["unset", "empty", "blank"])
def test_without_a_cap_the_client_is_built_with_no_arguments(tmp_path, monkeypatch, env):
    recorder = install_recorder(monkeypatch, HookedHub())
    if env is not None:
        monkeypatch.setenv(ENV_NAME, env)

    result = pull(new_archive(tmp_path), *TYPED)

    assert result.exit_code == 0, click.unstyle(result.output)
    assert built_with(recorder) == ((), {})


# --- criterion 4: one INFO line, before the first transfer ------------------


def test_a_capped_pull_logs_one_info_line_naming_rate_source_and_xet(tmp_path, monkeypatch):
    install_recorder(monkeypatch, HookedHub())

    result = pull(new_archive(tmp_path), "--max-rate", "20m", *TYPED)

    assert result.exit_code == 0, click.unstyle(result.output)
    lines = lines_of(result)
    line = sole(cap_info_lines(lines), "cap INFO", lines)
    assert RATE_TEXT in line  # canonical text, not the typed "20m"
    assert "--max-rate" in line
    assert ENV_NAME not in line  # the source is the flag
    first_transfer = next(i for i, x in enumerate(lines) if "downloading 1 of" in x)
    assert lines.index(line) < first_transfer


def test_an_env_supplied_cap_names_the_variable_as_its_source(tmp_path, monkeypatch):
    install_recorder(monkeypatch, HookedHub())
    monkeypatch.setenv(ENV_NAME, RATE_TEXT)

    result = pull(new_archive(tmp_path), *TYPED)

    assert result.exit_code == 0, click.unstyle(result.output)
    line = sole_cap_line(result)
    assert RATE_TEXT in line
    assert ENV_NAME in line


def test_a_no_op_repull_logs_no_cap_line_though_the_first_pull_did(tmp_path, monkeypatch):
    install_recorder(monkeypatch, HookedHub())
    archive = new_archive(tmp_path)
    first = pull(archive, "--max-rate", RATE_TEXT, *TYPED)
    assert first.exit_code == 0, click.unstyle(first.output)
    assert len(cap_info_lines(lines_of(first))) == 1  # positive control

    again = pull(archive, "--max-rate", RATE_TEXT, *TYPED)

    assert again.exit_code == 0, click.unstyle(again.output)
    assert "nothing new to pull" in click.unstyle(again.output)
    assert cap_info_lines(lines_of(again)) == []


def test_a_capped_plan_logs_no_cap_line_though_the_real_pull_does(tmp_path, monkeypatch):
    client = HookedHub()
    install_recorder(monkeypatch, client)

    real = pull(new_archive(tmp_path / "real"), "--max-rate", RATE_TEXT, *TYPED)
    assert real.exit_code == 0, click.unstyle(real.output)
    assert len(cap_info_lines(lines_of(real))) == 1  # positive control
    downloads_before_plan = list(client.download_calls)

    dry = pull(new_archive(tmp_path / "dry"), "--plan", "--max-rate", RATE_TEXT, *TYPED)

    assert dry.exit_code == 0, click.unstyle(dry.output)
    assert cap_info_lines(lines_of(dry)) == []
    assert client.download_calls == downloads_before_plan  # the plan moved nothing


# --- criterion 5: uncapped is byte-identical --------------------------------


def test_capped_and_uncapped_output_differ_only_by_the_cap_line(tmp_path, monkeypatch):
    install_recorder(monkeypatch, HookedHub())
    plain, capped = new_archive(tmp_path / "plain"), new_archive(tmp_path / "capped")

    without = pull(plain, *TYPED)
    with_cap = pull(capped, "--max-rate", RATE_TEXT, *TYPED)

    assert without.exit_code == with_cap.exit_code == 0

    def lines(result, archive):
        text = click.unstyle(result.output)
        return text.replace(str(archive.resolve()), "<A>").replace(str(archive), "<A>").splitlines()

    plain_lines, capped_lines = lines(without, plain), lines(with_cap, capped)
    added = cap_info_lines(capped_lines)
    assert len(added) == 1  # positive control: the cap changed something
    assert cap_info_lines(plain_lines) == []
    assert [line for line in capped_lines if line not in added] == plain_lines


def test_an_empty_env_value_prints_exactly_what_an_unset_one_does(tmp_path, monkeypatch):
    install_recorder(monkeypatch, HookedHub())
    unset_archive, empty_archive = new_archive(tmp_path / "u"), new_archive(tmp_path / "e")

    unset = pull(unset_archive, *TYPED)
    monkeypatch.setenv(ENV_NAME, "")
    empty = pull(empty_archive, *TYPED)
    monkeypatch.setenv(ENV_NAME, RATE_TEXT)
    capped = pull(new_archive(tmp_path / "c"), *TYPED)

    assert unset.exit_code == empty.exit_code == capped.exit_code == 0
    assert len(cap_info_lines(lines_of(capped))) == 1  # positive control: the env var is read

    def text(result, archive):
        return click.unstyle(result.output).replace(str(archive.resolve()), "<A>")

    assert text(empty, empty_archive) == text(unset, unset_archive)
    assert Q4_NAME in text(unset, unset_archive)
