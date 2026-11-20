"""Spec 0027 pass 6: the composed commands replay ``--replace``.

Every command the pull flow composes must reproduce the run it stands
in for, now including its ``--replace`` patterns: the Ctrl-C resume
hint, spec 0020's doc-refresh hint, and the new replace hint (which also
replays ``--refresh-docs``). A resumed run that lost a pattern would
stop again on the file it was told to replace.

Plus the composers alone: duplicates dropped, flag order fixed, and the
clean-text guard. That guard cannot be reached through the CLI: the
record's path validator rejects every character ``clean_text`` would
replace, so no recorded file can carry one. It is pinned at the
composer and at the hint dispatcher instead.

Shares the shapes and helpers of ``test_cli_pull_replace.py``.
"""

import shlex
from pathlib import Path

import click
from replace_shapes import (
    COMMIT_B,
    GEN_CONFIG,
    README,
    README_V2,
    REPO_ID,
    TEMPLATE,
    TEMPLATE_V2,
    hub_files,
)
from test_cli_pull_replace import (
    archive,  # noqa: F401 — pytest fixture
    changed,
    install_fake_hub,
    invoke,
    lead_in_lines,
    pull_args,
    stderr_text,
)

from llm_preserver.cli.pull_exec.error_hints import echo_recovery_hints
from llm_preserver.cli.resume_hint import (
    DOC_REFRESH_LEAD_IN,
    REPLACE_LEAD_IN,
    RESUME_HINT_LEAD_IN,
    _compose_pull_command,
    compose_replace_hint,
)
from llm_preserver.hub import PullReplaceableError
from llm_preserver.hub_discovery import ModelSummary

ROOT = Path("/archive")


def replace_values(argv: list[str]) -> list[str]:
    """The value of every ``--replace`` in an argv, in order."""
    return [argv[i + 1] for i, arg in enumerate(argv) if arg == "--replace"]


def command_of(line: str) -> list[str]:
    """A hint line's command, lead-in stripped and shell-split."""
    return shlex.split(line.split(": ", 1)[1])


# --- the Ctrl-C resume hint ----------------------------------------------


def test_the_ctrl_c_resume_hint_replays_replace(archive, monkeypatch, fake_hub_factory):  # noqa: F811
    client = changed(monkeypatch, fake_hub_factory, {TEMPLATE: TEMPLATE_V2})
    client.download_error = KeyboardInterrupt()
    client.fail_after_downloads = 0

    result = invoke(*pull_args(archive, "--replace", TEMPLATE, "--yes"))

    assert result.exit_code == 130, click.unstyle(result.output)
    final = click.unstyle(result.output).rstrip().splitlines()[-1]
    assert final.startswith(f"{RESUME_HINT_LEAD_IN}: ")
    assert replace_values(command_of(final)) == [TEMPLATE]


def test_the_plan_follow_up_for_a_picked_shape_replays_replace(
    archive,  # noqa: F811
    monkeypatch,
    fake_hub_factory,
):
    # No --include: the shape is typed at the file listing, so the
    # rehearsal owes the follow-up command, and it must carry the flag.
    changed(monkeypatch, fake_hub_factory, {TEMPLATE: TEMPLATE_V2})

    result = invoke("pull", REPO_ID, str(archive), "--plan", "--replace", TEMPLATE, stdin="*\n")

    assert result.exit_code == 0, click.unstyle(result.output)
    [line] = lead_in_lines(click.unstyle(result.stdout), RESUME_HINT_LEAD_IN)
    argv = command_of(line)
    assert replace_values(argv) == [TEMPLATE]
    assert "--plan" not in argv


# --- a shape picked inside discover -------------------------------------


def test_a_discover_walk_that_hits_the_stop_prints_the_replace_command(
    archive,  # noqa: F811
    monkeypatch,
    fake_hub_factory,
):
    # Criterion 8: "including ones shaped inside discover", where shell
    # history holds only the discover invocation.
    hit = ModelSummary(
        repo_id=REPO_ID, downloads=1, last_modified=None, gated=None, base_model=None
    )
    install_fake_hub(
        monkeypatch,
        fake_hub_factory(
            files=hub_files({TEMPLATE: TEMPLATE_V2}),
            commit=COMMIT_B,
            repo_id=REPO_ID,
            search_results=[hit],
        ),
    )

    # Search pick 1 -> pull this repo -> pick files -> pattern "*".
    result = invoke("discover", "hy4", str(archive), stdin="1\n0\n1\n*\n")

    assert result.exit_code == 5, click.unstyle(result.output)
    assert lead_in_lines(stderr_text(result)) == [
        f"{REPLACE_LEAD_IN}: llm-preserver pull {REPO_ID} {archive.resolve()} "
        f"--include '*' --replace {TEMPLATE}"
    ]


# --- the spec 0020 doc hint ----------------------------------------------


def test_the_doc_hint_replays_replace_only_when_the_run_had_it(
    archive,  # noqa: F811
    monkeypatch,
    fake_hub_factory,
):
    changed(monkeypatch, fake_hub_factory, {README: README_V2})
    plain = invoke(*pull_args(archive, "--yes"))
    with_flag = invoke(*pull_args(archive, "--replace", GEN_CONFIG, "--yes"))

    for result in (plain, with_flag):
        assert result.exit_code == 5, click.unstyle(result.output)
        assert lead_in_lines(stderr_text(result)) == []
    [plain_line] = lead_in_lines(stderr_text(plain), DOC_REFRESH_LEAD_IN)
    [flag_line] = lead_in_lines(stderr_text(with_flag), DOC_REFRESH_LEAD_IN)
    assert replace_values(command_of(plain_line)) == []
    assert replace_values(command_of(flag_line)) == [GEN_CONFIG]
    assert "--refresh-docs" in command_of(flag_line)


# --- the replace hint replays --refresh-docs and earlier patterns --------


def test_the_replace_hint_replays_refresh_docs_only_when_the_run_had_it(
    archive,  # noqa: F811
    monkeypatch,
    fake_hub_factory,
):
    changed(monkeypatch, fake_hub_factory, {TEMPLATE: TEMPLATE_V2})
    plain = invoke(*pull_args(archive, "--yes"))
    with_flag = invoke(*pull_args(archive, "--refresh-docs", "--yes"))

    [plain_line] = lead_in_lines(stderr_text(plain))
    [flag_line] = lead_in_lines(stderr_text(with_flag))
    assert "--refresh-docs" not in command_of(plain_line)
    flagged = command_of(flag_line)
    assert flagged[-3:] == ["--refresh-docs", "--replace", TEMPLATE]


def test_the_replace_hint_keeps_the_patterns_the_run_already_had(
    archive,  # noqa: F811
    monkeypatch,
    fake_hub_factory,
):
    changed(monkeypatch, fake_hub_factory, {TEMPLATE: TEMPLATE_V2})

    result = invoke(*pull_args(archive, "--replace", GEN_CONFIG, "--yes"))

    assert result.exit_code == 5, click.unstyle(result.output)
    [line] = lead_in_lines(stderr_text(result))
    assert replace_values(command_of(line)) == [GEN_CONFIG, TEMPLATE]


# --- the clean-text guard ------------------------------------------------


def test_a_hub_path_scrubbing_would_change_composes_no_command():
    clean = compose_replace_hint(REPO_ID, ROOT, hub_path="chat.jinja", include=["*"])
    hostile = compose_replace_hint(REPO_ID, ROOT, hub_path="chat\x1b[2J.jinja", include=["*"])

    assert clean is not None and clean.startswith(f"{REPLACE_LEAD_IN}: ")
    assert hostile is None


def test_the_dispatcher_prints_nothing_for_a_path_scrubbing_would_change(capsys):
    def hints_for(hub_path: str) -> list[str]:
        echo_recovery_hints(
            PullReplaceableError("changed upstream", hub_path=hub_path),
            REPO_ID,
            ROOT,
            include=["*"],
            select_all=False,
            roles=(),
            base_model=None,
            hf_logging=False,
            revision=None,
        )
        captured = capsys.readouterr()
        assert captured.out == ""
        return lead_in_lines(captured.err)

    assert len(hints_for("chat.jinja")) == 1
    assert hints_for("chat\x07.jinja") == []


# --- the composer --------------------------------------------------------


def test_duplicate_replace_patterns_are_composed_once():
    command = _compose_pull_command(
        REPO_ID, ROOT, include=["*"], replace=[TEMPLATE, GEN_CONFIG, TEMPLATE]
    )

    assert command is not None
    assert replace_values(shlex.split(command)) == [TEMPLATE, GEN_CONFIG]


def test_refresh_docs_precedes_every_replace():
    command = _compose_pull_command(
        REPO_ID, ROOT, include=["*"], refresh_docs=True, replace=[TEMPLATE, GEN_CONFIG]
    )

    assert command is not None
    assert shlex.split(command)[-5:] == [
        "--refresh-docs",
        "--replace",
        TEMPLATE,
        "--replace",
        GEN_CONFIG,
    ]


def test_a_hub_path_already_among_the_patterns_is_not_repeated():
    line = compose_replace_hint(
        REPO_ID, ROOT, hub_path=TEMPLATE, include=["*"], replace=[GEN_CONFIG, TEMPLATE]
    )

    assert line is not None
    assert replace_values(command_of(line)) == [GEN_CONFIG, TEMPLATE]
