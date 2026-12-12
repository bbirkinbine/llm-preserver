"""Hub-model walks skip ``@`` directories (spec 0036 criterion 18, migrate bullet).

``archive.iter_model_dirs`` is the one walk of ``models/`` that hub-model
code shares (``status``, ``verify``, ``migrate``); it lists
``<owner>/<repo>`` directories only, so a produced id's
``@NAMESPACE/NAME`` never reaches code that splits it as a repo id.
``migrate`` in place leaves a produced tree alone, and ``migrate --to``
no longer crashes on one: it copies the hub models and skips the ``@``
tree, which is already in the current layout (its destination is a
layout-2 archive, which cannot hold produced versions), naming each
skipped id with "not copied" in its output so none is dropped silently.

Expected red (test-first): ``iter_model_dirs`` still lists ``@`` ids,
and ``llm_preserver.produced`` does not exist (ModuleNotFoundError
naming the planned module) for the tests that admit a real version.
"""

from pathlib import Path

import click
import pytest
from migrate_shapes import output_of, tree_snapshot
from pairing_shapes import COMPANION_ID, MODEL_ID, Shelf
from produced_shapes import (
    PRODUCED_ID,
    admit,
    admit_request,
    hand_laid_version,
    make_output,
    produced_shelf,
)
from typer.testing import CliRunner

from llm_preserver.archive import iter_model_dirs

runner = CliRunner()


@pytest.fixture
def arch(tmp_path: Path) -> Shelf:
    return produced_shelf(tmp_path)


def test_the_model_walk_lists_hub_models_and_skips_produced_ids(arch: Shelf) -> None:
    hand_laid_version(arch.root, 1)

    assert [model_id for model_id, _ in iter_model_dirs(arch.root)] == [MODEL_ID, COMPANION_ID]


def test_migrate_in_place_leaves_a_produced_tree_untouched(
    arch: Shelf, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from llm_preserver.cli import app

    monkeypatch.delenv("LLM_PRESERVER_ARCHIVE", raising=False)
    admit(arch.root, admit_request(arch, make_output(tmp_path)))
    before = tree_snapshot(arch.root / "models" / "@acme")

    result = runner.invoke(app, ["migrate", str(arch.root), "--yes"])

    assert result.exit_code == 0, output_of(result)
    assert tree_snapshot(arch.root / "models" / "@acme") == before


def test_migrate_to_copies_the_hub_models_and_skips_the_produced_tree(
    arch: Shelf, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from llm_preserver.cli import app

    monkeypatch.delenv("LLM_PRESERVER_ARCHIVE", raising=False)
    admit(arch.root, admit_request(arch, make_output(tmp_path)))
    before = tree_snapshot(arch.root / "models" / "@acme")
    dest = tmp_path / "copy"

    result = runner.invoke(app, ["migrate", str(arch.root), "--to", str(dest), "--yes"])

    assert result.exit_code == 0, output_of(result)
    for model_id in (MODEL_ID, COMPANION_ID):
        assert (dest / "models" / model_id / "model-record.json").is_file(), model_id
    assert not (dest / "models" / "@acme").exists()
    assert tree_snapshot(arch.root / "models" / "@acme") == before
    # Left out, never dropped silently: the output names each skipped id
    # and says it was not copied (migrate has no --json mode).
    lines = click.unstyle(result.output).splitlines()
    named = [line for line in lines if PRODUCED_ID in line]
    assert any("not copied" in line for line in named), lines
