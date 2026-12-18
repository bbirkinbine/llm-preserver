"""What ``pull --whole-repo`` says when it only records the scope (spec 0041 criterion 11).

A whole-repo run over a complete archive moves no bytes, but the first
one records the scope, so "nothing new to pull" would hide a write and
"pulled ... into" would claim a transfer. It gets its own final line,
once. The scope itself stays out of the human-readable record: it is in
``model-record.json`` (and ``--json``) only. The rules for which scope is
recorded are in ``test_pull_scope.py``.

Expected red (test-first): no pull writes ``acquisition_scope`` yet, and
the run still ends with the plain no-op line.
"""

import json

import click
import pytest
from scope_shapes import COMMIT_A, plant_scope
from typer.testing import CliRunner

from llm_preserver.cli import app
from llm_preserver.records import RECORD_FILENAME, RENDERED_FILENAME

REPO_ID = "bartowski/tiny-chat-GGUF"
WEIGHT = "gguf/tiny-chat-Q4_K_M.gguf"
NO_OP_WORDS = ("is already archived in", "nothing new to pull")

runner = CliRunner()


@pytest.fixture
def archive(tmp_path, monkeypatch, fake_hub_factory):
    """An archive holding the whole repo, its scope unknown (as before schema 8)."""
    import llm_preserver.cli as cli_module

    root = tmp_path / "archive"
    root.mkdir()
    assert runner.invoke(app, ["init", str(root)]).exit_code == 0
    monkeypatch.setattr(cli_module, "HubClient", lambda: fake_hub_factory())
    whole_repo_pull(root)
    plant_scope(model_dir_of(root), None)
    return root


def whole_repo_pull(archive, *args) -> str:
    """Run the pull and return its final line (stdout only: the log goes to stderr)."""
    result = runner.invoke(app, ["pull", REPO_ID, str(archive), "--whole-repo", "--yes", *args])
    assert result.exit_code == 0, click.unstyle(result.output)
    return click.unstyle(result.stdout).strip().splitlines()[-1]


def model_dir_of(archive):
    return archive / "models" / "bartowski" / "tiny-chat-GGUF"


def scope_on_disk(archive):
    record = json.loads((model_dir_of(archive) / RECORD_FILENAME).read_text(encoding="utf-8"))
    return record["artifacts"][0].get("acquisition_scope")


@pytest.mark.parametrize(
    ("args", "expected"),
    [
        pytest.param((), ("was already archived", "recorded it as a whole-repo pull"), id="scope"),
        pytest.param(
            ("--role", "coding"),
            ("recorded the metadata you passed", "whole-repo"),
            id="scope-and-metadata",
        ),
    ],
)
def test_the_final_line_says_the_whole_repo_scope_was_recorded(archive, args, expected):
    final = whole_repo_pull(archive, *args)

    assert [words for words in expected if words not in final] == []
    assert f"pulled {REPO_ID} into" not in final
    assert "nothing new to pull" not in final


def test_repeating_the_run_prints_the_plain_no_op_line_and_rewrites_nothing(archive):
    first = whole_repo_pull(archive)
    record_path = model_dir_of(archive) / RECORD_FILENAME
    before = record_path.read_bytes()

    second = whole_repo_pull(archive)

    assert "recorded it as a whole-repo pull" in first
    assert [words for words in NO_OP_WORDS if words not in second] == []
    assert "recorded" not in second
    assert record_path.read_bytes() == before


def test_the_scope_is_absent_from_the_rendered_record_and_show(archive):
    whole_repo_pull(archive)

    shown = runner.invoke(app, ["show", REPO_ID, str(archive)])
    rendered = (model_dir_of(archive) / RENDERED_FILENAME).read_text(encoding="utf-8")

    assert shown.exit_code == 0
    assert scope_on_disk(archive) == {"scope": "whole-repo", "revision": COMMIT_A}
    for text in (click.unstyle(shown.output), rendered):
        assert WEIGHT in text
        assert "whole-repo" not in text.lower()
        assert "acquisition" not in text.lower()


def test_a_scope_that_cannot_be_written_stops_as_a_local_fault(archive, monkeypatch):
    """A complete archive on a read-only mount once ended in a traceback."""

    def refuse(record, model_dir):
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr("llm_preserver.pull_noop.save_record", refuse)

    result = runner.invoke(app, ["pull", REPO_ID, str(archive), "--whole-repo", "--yes"])

    assert result.exit_code == 3, click.unstyle(result.output)
    assert "Permission denied" in click.unstyle(result.output)
