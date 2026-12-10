"""Spec 0027 pass 6: ``pull --replace`` end to end through the CLI.

Criteria 1, 3, 4, 8 and 10 at the command line: the flag replaces a
changed non-weight file and keeps the old copy under its dated name;
the stop without the flag prints the exact command that resolves it,
and pasting that command finishes the pull; a weight never gets one; a
typo'd pattern is exit 2 before any byte moves; ``--plan`` shows the
dated name and writes nothing.

The archive is built by a real v1 pull (``replace_shapes.archived``),
the hub is ``FakeHubClient`` swapped in at the CLI seam, the date is
pinned through ``llm_preserver.supersede.utc_today``. Stderr is read on
its own stream and every line count runs on one stream only:
``result.output`` already folds stderr in (``AGENTS.md`` → Python code conventions).
The composers, the clean-text guard and the replay of other flags live
in ``test_cli_pull_replace_hints.py`` (300-line rule).
"""

import logging
import shlex
from pathlib import Path

import click
import pytest
from replace_shapes import (
    COMMIT_B,
    GEN_CONFIG,
    GEN_CONFIG_REL,
    GEN_CONFIG_V2,
    REPO_ID,
    TEMPLATE,
    TEMPLATE_DATED,
    TEMPLATE_REL,
    TEMPLATE_V2,
    V1,
    WEIGHT,
    WEIGHT_V2,
    archived,
    hub_files,
    model_dir,
    pin_today,
)
from typer.testing import CliRunner

from llm_preserver.cli import app
from llm_preserver.cli.resume_hint import DOC_REFRESH_LEAD_IN, REPLACE_LEAD_IN

runner = CliRunner()

# A hub path carrying every fnmatch metacharacter class but `*`: as a
# raw pattern `[v2]` is a character class and matches `chat2.jinja`, not
# this file, so only a glob-escaped pattern replaces it.
BRACKETED = "templates/chat[v2].jinja"
BRACKETED_V1 = b"{{ bracketed template v1 }}"
BRACKETED_V2 = b"{{ bracketed template, fixed upstream }}"


def stderr_text(result) -> str:
    """Stderr alone, unstyled."""
    return click.unstyle(result.stderr)


def output_text(result) -> str:
    """The combined stream, unstyled (substring asserts only)."""
    return click.unstyle(result.output)


def lead_in_lines(text: str, lead_in: str = REPLACE_LEAD_IN) -> list[str]:
    """Lines that start with a recovery lead-in."""
    return [line for line in text.splitlines() if line.startswith(f"{lead_in}: ")]


def install_fake_hub(monkeypatch, client) -> None:
    """Swap the CLI's hub-client seam for a fake (test_cli_pull.py pattern)."""
    import llm_preserver.cli as cli_module

    monkeypatch.setattr(cli_module, "HubClient", lambda: client)


def invoke(*args: str, stdin: str | None = None):
    """One CLI invocation, after dropping the previous run's log handler.

    ``setup_logging`` binds a handler to the runner's stderr, which the
    runner closes; a second invoke in one test would otherwise print a
    logging traceback into the output under test.
    """
    logging.getLogger("llm_preserver").handlers.clear()
    return runner.invoke(app, list(args), input=stdin)


def pull_args(archive: Path, *extra: str) -> list[str]:
    return ["pull", REPO_ID, str(archive), "--include", "*", *extra]


def sole_replace_command(result) -> str:
    """The one replace-hint line's command half, lead-in stripped."""
    err = stderr_text(result)
    assert result.exit_code == 5, output_text(result)
    lines = lead_in_lines(err)
    assert len(lines) == 1, err
    return lines[0].split(": ", 1)[1]


def paste(command: str):
    """Run a printed command the way a paste would, plus ``--yes``."""
    argv = shlex.split(command)
    assert argv[0] == "llm-preserver", argv
    return invoke(*argv[1:], "--yes")


def tree_bytes(root: Path) -> dict[str, bytes]:
    """Every file under ``root`` with its bytes, by relative path."""
    return {
        str(path.relative_to(root)): path.read_bytes()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


@pytest.fixture
def archive(tmp_path, fake_hub_factory, monkeypatch):
    pin_today(monkeypatch)
    return archived(tmp_path, fake_hub_factory)


def changed(monkeypatch, fake_hub_factory, overrides, extra=None):
    """Serve the repo one upstream revision later; return the client."""
    client = fake_hub_factory(files=hub_files(overrides, extra), commit=COMMIT_B)
    install_fake_hub(monkeypatch, client)
    return client


# --- criterion 1: the flag replaces and keeps the old copy ----------------


def test_replace_swaps_a_changed_template_and_keeps_the_archived_copy(
    archive, monkeypatch, fake_hub_factory
):
    changed(monkeypatch, fake_hub_factory, {TEMPLATE: TEMPLATE_V2})

    result = invoke(*pull_args(archive, "--replace", TEMPLATE, "--yes"))

    assert result.exit_code == 0, output_text(result)
    home = model_dir(archive)
    assert (home / TEMPLATE_REL).read_bytes() == TEMPLATE_V2
    assert (home / TEMPLATE_DATED).read_bytes() == V1[TEMPLATE][0]


def test_replace_is_repeatable_and_each_pattern_replaces_its_file(
    archive, monkeypatch, fake_hub_factory
):
    changed(monkeypatch, fake_hub_factory, {TEMPLATE: TEMPLATE_V2, GEN_CONFIG: GEN_CONFIG_V2})

    result = invoke(*pull_args(archive, "--replace", TEMPLATE, "--replace", GEN_CONFIG, "--yes"))

    assert result.exit_code == 0, output_text(result)
    home = model_dir(archive)
    assert (home / TEMPLATE_REL).read_bytes() == TEMPLATE_V2
    assert (home / GEN_CONFIG_REL).read_bytes() == GEN_CONFIG_V2
    assert (home / f"{GEN_CONFIG_REL}.superseded-2026-11-20").read_bytes() == V1[GEN_CONFIG][0]


# --- criterion 8: the stop prints the command that resolves it ------------


def test_the_stop_prints_the_replace_command_directly_below_the_error(
    archive, monkeypatch, fake_hub_factory
):
    changed(monkeypatch, fake_hub_factory, {TEMPLATE: TEMPLATE_V2})

    result = invoke(*pull_args(archive, "--yes"))

    lines = stderr_text(result).splitlines()
    assert result.exit_code == 5, lines
    error_at = next(i for i, line in enumerate(lines) if line.startswith("error [integrity]"))
    assert "--replace" in lines[error_at] and "kept" in lines[error_at]
    assert lines[error_at + 1] == (
        f"{REPLACE_LEAD_IN}: llm-preserver pull {REPO_ID} {archive.resolve()} "
        f"--include '*' --replace {shlex.quote(TEMPLATE)}"
    )
    assert len(lead_in_lines(stderr_text(result))) == 1
    assert REPLACE_LEAD_IN not in click.unstyle(result.stdout)


def test_pasting_the_printed_replace_command_finishes_the_pull(
    archive, monkeypatch, fake_hub_factory
):
    changed(monkeypatch, fake_hub_factory, {TEMPLATE: TEMPLATE_V2})
    command = sole_replace_command(invoke(*pull_args(archive, "--yes")))
    assert "--yes" not in shlex.split(command)

    replayed = paste(command)

    assert replayed.exit_code == 0, output_text(replayed)
    home = model_dir(archive)
    assert (home / TEMPLATE_REL).read_bytes() == TEMPLATE_V2
    assert (home / TEMPLATE_DATED).read_bytes() == V1[TEMPLATE][0]


def test_a_bracketed_hub_path_is_glob_escaped_and_the_paste_replaces_it(
    tmp_path, monkeypatch, fake_hub_factory
):
    pin_today(monkeypatch)
    extra_v1 = [(BRACKETED, BRACKETED_V1, False)]
    root = tmp_path / "archive"
    invoke("init", str(root))
    install_fake_hub(monkeypatch, fake_hub_factory(files=hub_files(extra=extra_v1)))
    assert invoke(*pull_args(root, "--yes")).exit_code == 0
    changed(monkeypatch, fake_hub_factory, {}, extra=[(BRACKETED, BRACKETED_V2, False)])

    command = sole_replace_command(invoke(*pull_args(root, "--yes")))
    assert shlex.split(command)[-2:] == ["--replace", "templates/chat[[]v2].jinja"]
    replayed = paste(command)

    assert replayed.exit_code == 0, output_text(replayed)
    home = model_dir(root)
    assert (home / "hf-snapshot" / BRACKETED).read_bytes() == BRACKETED_V2
    kept = home / "hf-snapshot" / f"{BRACKETED}.superseded-2026-11-20"
    assert kept.read_bytes() == BRACKETED_V1


# --- criterion 3: a weight never gets a way out ---------------------------


def test_a_changed_weight_under_replace_star_stops_with_no_command(
    archive, monkeypatch, fake_hub_factory
):
    changed(monkeypatch, fake_hub_factory, {WEIGHT: WEIGHT_V2})

    result = invoke(*pull_args(archive, "--replace", "*", "--yes"))

    err = stderr_text(result)
    assert result.exit_code == 5, err
    assert "--replace does not apply to weights" in err
    assert lead_in_lines(err) == []
    assert lead_in_lines(err, DOC_REFRESH_LEAD_IN) == []
    assert "llm-preserver pull" not in output_text(result)
    assert (model_dir(archive) / "hf-snapshot" / WEIGHT).read_bytes() == V1[WEIGHT][0]


# --- criterion 4: a pattern that matches nothing is a typo ---------------


def test_a_replace_pattern_matching_nothing_is_exit_2_before_any_download(
    archive, monkeypatch, fake_hub_factory
):
    client = changed(monkeypatch, fake_hub_factory, {})

    result = invoke(*pull_args(archive, "--replace", "nope*", "--yes"))

    err = stderr_text(result)
    assert result.exit_code == 2, err
    assert "error [user input]" in err
    assert "nope*" in err
    assert client.download_calls == []


# --- criterion 10: --plan names the dated copy and writes nothing ----------


def test_plan_with_replace_names_the_dated_copy_and_writes_nothing(
    archive, monkeypatch, fake_hub_factory
):
    client = changed(monkeypatch, fake_hub_factory, {TEMPLATE: TEMPLATE_V2})
    before = tree_bytes(archive)

    result = invoke(*pull_args(archive, "--plan", "--replace", TEMPLATE))

    out = click.unstyle(result.stdout)
    assert result.exit_code == 0, output_text(result)
    [row] = [line for line in out.splitlines() if TEMPLATE in line and "replaces" in line]
    assert row.endswith(f"  — replaces the archived copy, kept as {TEMPLATE_DATED}")
    assert tree_bytes(archive) == before
    assert client.download_calls == []


def test_a_plan_stop_prints_the_replace_command_without_plan(
    archive, monkeypatch, fake_hub_factory
):
    changed(monkeypatch, fake_hub_factory, {TEMPLATE: TEMPLATE_V2})

    command = sole_replace_command(invoke(*pull_args(archive, "--plan")))

    argv = shlex.split(command)
    assert argv[-2:] == ["--replace", TEMPLATE]
    assert "--plan" not in argv
    assert "--yes" not in argv
