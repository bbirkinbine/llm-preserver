"""``remove`` wiring for produced versions (spec 0036 criterion 20).

The guards themselves are pinned in ``test_remove_recipes.py``; these
tests pin what only the command shows. ``remove @NAMESPACE/NAME
--version N`` previews the version (named ``@NAMESPACE/NAME v<N>``)
and removes it under ``--yes``, with the hub model's preview-then-
confirm contract: a non-TTY run without ``--yes`` is refused at exit 2,
and Ctrl-C mid-removal prints a re-run command that carries
``--version``. Flag misuse is refused at exit 2 naming the flag: an
``@`` id without ``--version``, ``--version`` on a hub id, and file
patterns or ``--allow-partly-paired`` (spec 0042) on a version. A hub
file a recipe pins is refused at exit 2 naming the version; a recipe
this tool cannot read is exit 1. A version a pairing uses is refused at
exit 2 naming the pairing, deleting nothing (spec 0037 criterion 10).
After a removal, ``verify`` reports nothing left of the removed version.

Output is ``click.unstyle``d; nothing here counts lines through a
stderr merge.

Expected red (test-first): ``remove`` has no ``--version`` option
(usage error), refuses an ``@`` id as malformed at exit 1, and does not
consult recipes (behavior-level AssertionError). Spec 0038 pass 2: the
plan does not count a stored aux copy (behavior-level AssertionError);
pass 3: nor a license copy.
"""

import os
import re
import shlex
from pathlib import Path

import click
import pytest
import typer.testing
from license_shapes import COPIED, LICENSE_REL, lay_license_copy
from migrate_shapes import tree_snapshot
from pairing_shapes import COMPANION_ID, MMPROJ_REL, MODEL_ID, Shelf, pair, request
from produced_shapes import (
    OUTPUT,
    OUTPUT_REL,
    PRODUCED_ID,
    admit_version,
    plant_newer_recipe,
    produced_shelf,
    version_path,
    version_snapshot,
)
from stored_aux_shapes import STORED, lay_stored_aux, stored_rel
from typer.testing import CliRunner, Result

from llm_preserver.cli import app
from llm_preserver.pull_preflight import human_size

runner = CliRunner()
LABEL = f"{PRODUCED_ID} v1"


@pytest.fixture
def arch(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Shelf:
    monkeypatch.delenv("LLM_PRESERVER_ARCHIVE", raising=False)
    built = produced_shelf(tmp_path)
    admit_version(built, tmp_path)
    return built


def remove(root: Path, model_id: str, *extra: str, stdin: str | None = None) -> tuple[Result, str]:
    result = runner.invoke(app, ["remove", model_id, str(root), *extra], input=stdin)
    return result, click.unstyle(result.output)


def verify(root: Path) -> tuple[Result, str]:
    result = runner.invoke(app, ["verify", str(root)])
    return result, click.unstyle(result.output)


def version_lines(out: str, version: int) -> list[str]:
    """Lines naming ``PRODUCED_ID`` and ``v<version>`` as a word."""
    return [
        line
        for line in out.splitlines()
        if PRODUCED_ID in line and re.search(rf"\bv{version}\b", line)
    ]


def test_the_preview_names_the_version_and_declining_removes_nothing(
    arch: Shelf, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(typer.testing._NamedTextIOWrapper, "isatty", lambda self: True)
    before = version_snapshot(version_path(arch.root))

    result, out = remove(arch.root, PRODUCED_ID, "--version", "1", stdin="n\n")

    assert result.exit_code == 0, out
    assert LABEL in out
    assert human_size(len(OUTPUT)) in out
    assert "nothing removed" in out
    assert version_snapshot(version_path(arch.root)) == before


def test_yes_removes_the_version_and_prints_a_result_line_naming_it(arch: Shelf) -> None:
    result, out = remove(arch.root, PRODUCED_ID, "--version", "1", "--yes")

    assert result.exit_code == 0, out
    assert any(line.startswith("removed") and LABEL in line for line in out.splitlines()), out
    assert not version_path(arch.root).exists()


def test_non_tty_without_yes_refuses_at_exit_two_naming_the_bypass(arch: Shelf) -> None:
    before = tree_snapshot(arch.root)

    result, out = remove(arch.root, PRODUCED_ID, "--version", "1")

    assert result.exit_code == 2, out
    assert "--yes" in out
    assert tree_snapshot(arch.root) == before


def test_ctrl_c_mid_removal_prints_a_rerun_command_carrying_the_version(
    arch: Shelf, monkeypatch: pytest.MonkeyPatch
) -> None:
    def interrupt(*args: object, **kwargs: object) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr(os, "unlink", interrupt)
    monkeypatch.setattr(os, "remove", interrupt)

    result = runner.invoke(app, ["remove", PRODUCED_ID, str(arch.root), "--version", "1", "--yes"])

    assert result.exit_code == 130, click.unstyle(result.output)
    final_line = click.unstyle(result.stdout).rstrip().splitlines()[-1]
    assert f"remove {shlex.quote(PRODUCED_ID)}" in final_line
    assert "--version 1" in final_line
    assert str(arch.root.resolve()) in final_line
    assert "--yes" not in final_line


@pytest.mark.parametrize(
    ("model_id", "extra", "named"),
    [
        (PRODUCED_ID, [], ["--version"]),
        (COMPANION_ID, ["--version", "1"], ["--version", COMPANION_ID]),
        (PRODUCED_ID, ["--version", "1", "--include", "gguf/*"], ["--include"]),
        (PRODUCED_ID, ["--version", "1", "--allow-partly-paired"], ["--allow-partly-paired"]),
    ],
    ids=[
        "at-id-without-version",
        "version-on-a-hub-id",
        "patterns-on-a-version",
        "partly-paired-override-on-a-version",
    ],
)
def test_flag_misuse_is_refused_at_exit_two_naming_the_flag(
    arch: Shelf, model_id: str, extra: list[str], named: list[str]
) -> None:
    before = tree_snapshot(arch.root)

    result, out = remove(arch.root, model_id, *extra, "--yes")

    assert result.exit_code == 2, out
    assert "No such option" not in out  # the rule refuses it, not the parser
    for text in named:
        assert text in out
    assert tree_snapshot(arch.root) == before


def test_removing_a_hub_model_a_recipe_pins_is_refused_at_exit_two(arch: Shelf) -> None:
    before = tree_snapshot(arch.root)

    result, out = remove(arch.root, MODEL_ID, "--yes")

    assert result.exit_code == 2, out
    assert LABEL in out
    assert tree_snapshot(arch.root) == before


def test_a_newer_recipe_makes_remove_fail_at_exit_one(arch: Shelf) -> None:
    plant_newer_recipe(version_path(arch.root))
    before = tree_snapshot(arch.root)

    result, out = remove(arch.root, MODEL_ID, "--include", MMPROJ_REL, "--yes")

    assert result.exit_code == 1, out
    assert LABEL in out
    assert tree_snapshot(arch.root) == before


def test_removing_a_version_a_pairing_uses_is_refused_at_exit_two_deleting_nothing(
    arch: Shelf,
) -> None:
    # Spec 0037 criterion 10; the guard's cases live in
    # test_remove_pairings_produced.py.
    paired = pair(
        arch.root, request(arch, model_id=PRODUCED_ID, files=[f"v1/{OUTPUT_REL}:primary"])
    )
    pairing_dir = Path(paired.path)  # type: ignore[attr-defined]
    before = tree_snapshot(arch.root)

    result, out = remove(arch.root, PRODUCED_ID, "--version", "1", "--yes")

    assert result.exit_code == 2, out
    assert paired.id in out  # type: ignore[attr-defined]
    assert (version_path(arch.root) / OUTPUT_REL).is_file()
    assert (pairing_dir / "pairing.json").is_file()
    assert tree_snapshot(arch.root) == before


@pytest.mark.parametrize("versions", [2, 1], ids=["one-of-two", "the-last"])
def test_verify_reports_nothing_left_of_a_removed_version(
    arch: Shelf, tmp_path: Path, versions: int
) -> None:
    if versions == 2:
        admit_version(arch, tmp_path, content=b"a second q4, requantized")
    removed, removed_out = remove(arch.root, PRODUCED_ID, "--version", "1", "--yes")
    assert removed.exit_code == 0, removed_out

    result, out = verify(arch.root)

    assert result.exit_code == 0, out
    assert version_lines(out, 1) == [], out
    if versions == 2:
        assert version_lines(out, 2), out
    else:
        assert PRODUCED_ID not in out


def test_removing_a_version_counts_and_sweeps_its_stored_aux_copy(arch: Shelf) -> None:
    # Spec 0038 criteria 9, 13: the stored copy's size comes from the recipe.
    lay_stored_aux(version_path(arch.root))

    result, out = remove(arch.root, PRODUCED_ID, "--version", "1", "--yes")

    assert result.exit_code == 0, out
    assert any(
        stored_rel() in line and human_size(len(STORED)) in line and "recipe copy" in line
        for line in out.splitlines()
    ), out
    total = human_size(len(OUTPUT) + len(STORED))
    assert any(
        line.startswith("removed") and f"2 files, {total}" in line for line in out.splitlines()
    ), out
    assert not version_path(arch.root).exists()


def test_removing_a_version_counts_and_sweeps_its_license_copy(arch: Shelf) -> None:
    # Spec 0038 criteria 9, 13: the license copy's size comes from the recipe.
    stored_as = lay_license_copy(version_path(arch.root))
    size = len(COPIED[LICENSE_REL])

    result, out = remove(arch.root, PRODUCED_ID, "--version", "1", "--yes")

    assert result.exit_code == 0, out
    assert any(
        stored_as in line and human_size(size) in line and "recipe copy" in line
        for line in out.splitlines()
    ), out
    total = human_size(len(OUTPUT) + size)
    assert any(
        line.startswith("removed") and f"2 files, {total}" in line for line in out.splitlines()
    ), out
    assert not version_path(arch.root).exists()


def test_a_newer_version_s_plan_lists_and_counts_its_recipe_copies_from_disk(
    arch: Shelf,
) -> None:
    # Review round 1: with the recipe unreadable, the copies under recipe/ were
    # swept but neither listed nor counted.
    lay_stored_aux(version_path(arch.root))
    stored_as = lay_license_copy(version_path(arch.root))
    plant_newer_recipe(version_path(arch.root))
    copies = {stored_rel(): len(STORED), stored_as: len(COPIED[LICENSE_REL])}

    result, out = remove(arch.root, PRODUCED_ID, "--version", "1", "--yes")

    assert result.exit_code == 0, out
    for rel, size in copies.items():
        (line,) = [line for line in out.splitlines() if rel in line and "removed" not in line]
        assert human_size(size) in line and "recipe copy" in line, line
    total = human_size(len(OUTPUT) + sum(copies.values()))
    assert any(
        line.startswith("removed") and f"3 files, {total}" in line for line in out.splitlines()
    ), out
    assert not version_path(arch.root).exists()
