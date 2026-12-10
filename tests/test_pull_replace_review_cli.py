"""Spec 0027 review round, at the command line.

The CLI half of ``test_pull_replace_review.py`` (300-line rule):

- A target that vanished between planning and the move is exit 5 (an
  integrity stop), not exit 3 (a filesystem failure).
- ``--revision`` and ``--replace`` combine (the spec's Notes): after a
  default-branch pull advanced the artifact to commit B, a
  ``--revision B`` pull hits the replace stop, its printed command
  replays ``--revision B``, and pasting it records the file at B.
- ``--plan`` over a crashed replacement (state (b)) marks the template
  as already in place and names the kept copy it will record, writing
  nothing.

Every one mutation-proved in a scratch copy. Stderr is read on its own
stream; no line is counted on the combined output
(``AGENTS.md`` → Python code conventions).
"""

import shlex

import click
import pytest
from replace_shapes import (
    COMMIT_B,
    TEMPLATE,
    TEMPLATE_DATED,
    TEMPLATE_REL,
    TEMPLATE_V2,
    archived,
    do_pull,
    entries,
    hub_files,
    model_dir,
    pin_today,
)
from test_cli_pull_replace import (
    install_fake_hub,
    invoke,
    output_text,
    paste,
    pull_args,
    sole_replace_command,
    tree_bytes,
)
from test_pull_replace_recovery import fail_once_recording

import llm_preserver.hub as hub
from llm_preserver.file_locks import unlink_locked
from llm_preserver.records import load_record


@pytest.fixture
def archive(tmp_path, fake_hub_factory, monkeypatch):
    pin_today(monkeypatch)
    return archived(tmp_path, fake_hub_factory)


def v2_client(fake_hub_factory, extra=None):
    return fake_hub_factory(files=hub_files({TEMPLATE: TEMPLATE_V2}, extra), commit=COMMIT_B)


# --- a vanished target is an integrity stop -------------------------------


def test_a_target_deleted_between_planning_and_the_move_exits_5(
    archive, monkeypatch, fake_hub_factory
):
    client = v2_client(fake_hub_factory)
    target = model_dir(archive) / TEMPLATE_REL
    real = client.download
    fired = []

    def download(*args, **kwargs):
        if not fired:
            fired.append(True)
            unlink_locked(target)  # after planning, before the move
        return real(*args, **kwargs)

    client.download = download
    install_fake_hub(monkeypatch, client)

    result = invoke(*pull_args(archive, "--replace", TEMPLATE, "--yes"))

    assert fired, "the tamper never ran"
    assert result.exit_code == 5, output_text(result)
    assert "error [integrity]" in click.unstyle(result.stderr)


# --- --revision combines with --replace -----------------------------------

NEW_FILE = "special_tokens_map.json"


def test_a_revision_pull_that_hits_the_replace_stop_replays_the_revision_and_completes(
    archive, monkeypatch, fake_hub_factory
):
    # Upstream moved to B: the template changed and a new file appeared.
    # A default pull of the new file alone advances the artifact to B
    # while the template keeps its A pin, so --revision B passes the
    # spec 0024 guard and reaches the replacement stop.
    extra = [(NEW_FILE, b'{"bos": "<s>"}', False)]
    do_pull(archive, v2_client(fake_hub_factory, extra), include=[NEW_FILE])
    [artifact] = load_record(model_dir(archive)).artifacts
    assert artifact.revision == COMMIT_B
    install_fake_hub(monkeypatch, v2_client(fake_hub_factory, extra))

    command = sole_replace_command(invoke(*pull_args(archive, "--revision", COMMIT_B, "--yes")))
    argv = shlex.split(command)
    assert argv[argv.index("--revision") + 1] == COMMIT_B
    assert argv[argv.index("--replace") + 1] == TEMPLATE

    replayed = paste(command)

    assert replayed.exit_code == 0, output_text(replayed)
    recorded = entries(archive)
    assert recorded[TEMPLATE_REL].revision == COMMIT_B
    assert recorded[TEMPLATE_DATED].is_superseded


# --- --plan over a crashed replacement ------------------------------------


@pytest.fixture
def crashed(archive, fake_hub_factory, monkeypatch):
    """Crash state (b): new bytes moved in, the record never written."""
    state = fail_once_recording(monkeypatch)
    with pytest.raises((hub.PullError, OSError)):
        do_pull(archive, v2_client(fake_hub_factory), replace=[TEMPLATE])
    assert not state["armed"], "the injected fault never fired"
    monkeypatch.undo()
    pin_today(monkeypatch)
    install_fake_hub(monkeypatch, v2_client(fake_hub_factory))
    return archive


def plan_lines(archive):
    result = invoke(*pull_args(archive, "--replace", TEMPLATE, "--plan"))
    assert result.exit_code == 0, output_text(result)
    return click.unstyle(result.stdout).splitlines()


def test_plan_marks_a_template_already_in_place_from_an_interrupted_pull(crashed):
    before = tree_bytes(crashed)

    lines = plan_lines(crashed)

    [row] = [line for line in lines if line.rstrip().split("  — ")[0].endswith(f" {TEMPLATE}")]
    assert row.endswith("  — already in place from an interrupted pull; will be recorded"), row
    assert tree_bytes(crashed) == before  # nothing written


def test_plan_names_the_kept_copy_it_will_record(crashed):
    before = tree_bytes(crashed)

    lines = plan_lines(crashed)

    assert (
        f"will record kept copy {TEMPLATE_DATED} (left by an interrupted replacement)" in lines
    ), lines
    assert tree_bytes(crashed) == before
