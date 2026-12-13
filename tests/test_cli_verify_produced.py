"""``verify`` wiring for produced versions (spec 0036 criterion 18, verify bullet).

The per-version checks are pinned in ``test_verify_produced.py``; these
tests pin what only the command shows: a whole-archive ``verify``
checks every version and names it (``@NAMESPACE/NAME`` and ``v<N>`` on
one line); any drift inside a version exits 5; ``--quick`` still checks
the recipe (it is small); ``verify --repo @NAMESPACE/NAME`` checks only
that id's versions and a hub ``--repo`` none; an archive holding only
produced versions is not "empty"; a version a newer tool wrote is shown
as newer and is not drift; ``verify`` never rewrites anything
inside a version, ``manifest-sha256.txt`` included; and anything under
``models/@NAMESPACE/`` that is not a valid id or a ``v<N>`` version
directory (a copied ``v2 copy/``, a ``v01/``, a loose file, a symlink,
an invalid id) is drift naming its path.

Output is ``click.unstyle``d; nothing here counts lines through a
stderr merge.

Expected red (test-first): ``verify`` skips ``@`` directories (the
hub-model walk does) and ``--repo`` refuses an ``@`` id as a malformed
repo id (behavior-level AssertionError on the exit code or the output).
"""

import re
import shutil
from pathlib import Path

import click
import pytest
from pairing_shapes import MODEL_ID, Shelf
from produced_shapes import (
    OUTPUT,
    OUTPUT_REL,
    PRODUCED_ID,
    admit,
    admit_request,
    admit_version,
    make_output,
    plant_newer_recipe,
    produced_only_archive,
    produced_shelf,
    unlock,
    version_path,
    version_snapshot,
)
from typer.testing import CliRunner, Result

from llm_preserver.cli import app

runner = CliRunner()
OTHER_ID = "@acme/tiny-chat-q2"


@pytest.fixture
def arch(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Shelf:
    monkeypatch.delenv("LLM_PRESERVER_ARCHIVE", raising=False)
    built = produced_shelf(tmp_path)
    admit_version(built, tmp_path)
    return built


def verify(root: Path, *argv: str) -> tuple[Result, str]:
    result = runner.invoke(app, ["verify", str(root), *argv])
    return result, click.unstyle(result.output)


def version_lines(out: str, produced_id: str = PRODUCED_ID, version: int = 1) -> list[str]:
    """Lines naming ``produced_id`` and ``v<version>`` as a word."""
    return [
        line
        for line in out.splitlines()
        if produced_id in line and re.search(rf"\bv{version}\b", line)
    ]


def damage_output(root: Path, produced_id: str = PRODUCED_ID) -> None:
    target = version_path(root, 1, produced_id) / OUTPUT_REL
    unlock(target)
    target.write_bytes(bytes(reversed(OUTPUT)))


def damage_recipe(root: Path) -> None:
    target = version_path(root) / "recipe" / "recipe.json"
    unlock(target)
    before = target.read_bytes()
    target.write_bytes(before.replace(b'"note": null', b'"note": "by hand"'))
    assert target.read_bytes() != before


def test_an_intact_version_is_named_and_exits_zero(arch: Shelf) -> None:
    result, out = verify(arch.root)

    assert result.exit_code == 0, out
    assert version_lines(out), out


def test_drift_inside_a_version_exits_five_naming_the_version(arch: Shelf) -> None:
    damage_output(arch.root)

    result, out = verify(arch.root)

    assert result.exit_code == 5, out
    assert version_lines(out), out
    assert OUTPUT_REL in out


def test_quick_still_checks_the_recipe(arch: Shelf) -> None:
    damage_recipe(arch.root)

    result, out = verify(arch.root, "--quick")

    assert result.exit_code == 5, out
    assert any("recipe.json" in line for line in out.splitlines()), out


def test_repo_with_a_produced_id_checks_only_that_ids_versions(arch: Shelf, tmp_path: Path) -> None:
    admit_version(arch, tmp_path, content=b"a q2 made the same way", produced_id=OTHER_ID)
    damage_output(arch.root)  # PRODUCED_ID is damaged, OTHER_ID intact

    clean, clean_out = verify(arch.root, "--repo", OTHER_ID)
    damaged, damaged_out = verify(arch.root, "--repo", PRODUCED_ID)

    assert clean.exit_code == 0, clean_out
    assert version_lines(clean_out, OTHER_ID), clean_out
    assert PRODUCED_ID not in clean_out
    assert damaged.exit_code == 5, damaged_out
    assert version_lines(damaged_out), damaged_out


def test_repo_with_a_hub_id_does_not_check_produced_versions(arch: Shelf) -> None:
    damage_output(arch.root)

    result, out = verify(arch.root, "--repo", MODEL_ID)

    assert result.exit_code == 0, out
    assert PRODUCED_ID not in out


def test_an_archive_holding_only_produced_versions_is_not_empty(
    arch: Shelf, tmp_path: Path
) -> None:
    # Copied without its hub inputs or sources/: the version's inputs and
    # tool commit are missing there, so it is checked and found drifted.
    alone = produced_only_archive(arch, tmp_path / "alone")

    result, out = verify(alone)

    assert "archive is empty" not in out
    assert version_lines(out), out
    assert result.exit_code == 5, out


def test_a_recipe_input_whose_version_needs_a_newer_reader_exits_three_not_fully_checked(
    arch: Shelf, tmp_path: Path
) -> None:
    # Spec 0038 criterion 10; the per-version rule is in test_verify_produced_stored.py.
    local = make_output(tmp_path, "b.gguf", b"bytes made from q4", subdir="b-run")
    inputs = [f"{PRODUCED_ID}/v1/{OUTPUT_REL}"]
    admit(arch.root, admit_request(arch, local, produced_id=OTHER_ID, inputs=inputs))
    plant_newer_recipe(version_path(arch.root))

    result, out = verify(arch.root, "--repo", OTHER_ID)

    assert result.exit_code == 3, out
    (line,) = version_lines(out, OTHER_ID)
    assert "not fully checked" in line, out
    assert any(
        text.strip().startswith("not checked:") and PRODUCED_ID in text for text in out.splitlines()
    ), out


def test_a_version_a_newer_tool_wrote_is_shown_as_newer_and_is_not_drift(arch: Shelf) -> None:
    plant_newer_recipe(version_path(arch.root))

    result, out = verify(arch.root)

    assert result.exit_code != 5, out
    named = version_lines(out)
    assert named, out
    assert all("newer" in line for line in named), named


@pytest.mark.parametrize("argv", [[], ["--quick"]], ids=["full", "quick"])
@pytest.mark.parametrize("damaged", [False, True], ids=["intact", "damaged"])
def test_verify_never_rewrites_anything_inside_a_version(
    arch: Shelf, argv: list[str], damaged: bool
) -> None:
    if damaged:
        damage_output(arch.root)
    before = version_snapshot(version_path(arch.root))

    _, out = verify(arch.root, *argv)

    assert version_lines(out), out  # the version was read, not skipped
    assert version_snapshot(version_path(arch.root)) == before


def _plant_stray(models: Path, kind: str) -> str:
    """Leave something under ``models/@acme/`` that is no id or version; return its path."""
    home = models / "@acme" / "tiny-chat-q4"
    v1 = home / "v1"
    if kind in ("v2 copy", "v01"):
        shutil.copytree(v1, home / kind)  # a Finder copy, a zero-padded hand copy
        return f"@acme/tiny-chat-q4/{kind}"
    if kind == "symlink":
        (home / "v3").symlink_to(v1)
        return "@acme/tiny-chat-q4/v3"
    if kind == "loose-file":
        (home / "notes.txt").write_text("left here by hand\n", encoding="utf-8")
        return "@acme/tiny-chat-q4/notes.txt"
    if kind == "loose-file-in-namespace":
        (models / "@acme" / "README.txt").write_text("left here\n", encoding="utf-8")
        return "@acme/README.txt"
    (models / "@acme" / "bad!").mkdir()
    return "@acme/bad!"


@pytest.mark.parametrize(
    "kind",
    ["v2 copy", "v01", "symlink", "loose-file", "loose-file-in-namespace", "invalid-id"],
)
def test_anything_under_a_namespace_that_is_no_id_or_version_is_drift_naming_it(
    arch: Shelf, kind: str
) -> None:
    stray = _plant_stray(arch.root / "models", kind)

    result, out = verify(arch.root)

    assert result.exit_code == 5, out
    assert stray.replace(" ", "") in re.sub(r"\s+", "", out), out
