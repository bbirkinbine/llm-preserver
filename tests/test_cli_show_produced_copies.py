"""``show @NAMESPACE/NAME`` lists the copies a version stores (spec 0038 criterion 7).

Under each version, an auxiliary input the recipe marks stored prints
with ``stored`` and its path inside the version, ``recipe/auxiliary/<name>``;
one recorded by hash only keeps ``not stored``, in the same version.
Each license copy the recipe lists prints under the input licenses
block (after its header, before the version's ``files:``) with its
model and stored path, and ``via`` the version it came through when
carried.
The stored version is laid by hand (``stored_aux_shapes``), so this
pins ``show`` whatever ``admit`` does. Output is ``click.unstyle``d;
nothing here counts lines.

Expected red (test-first, pass 2): every aux input prints ``not
stored`` and no path (behavior-level ``AssertionError``). Pass 3: no
license copy is printed (behavior-level ``AssertionError``).
"""

from pathlib import Path

import click
import pytest
from license_shapes import COPIED, LICENSE_REL, NOTICE_REL, lay_license_copy, license_dest
from pairing_shapes import MODEL_ID, Shelf
from produced_shapes import PRODUCED_ID, admit_version, make_output, produced_shelf, version_path
from stored_aux_shapes import STORED_NAME, lay_stored_aux, stored_rel
from typer.testing import CliRunner

from llm_preserver.cli import app

HASHED_NAME = "imatrix.dat"


@pytest.fixture
def arch(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Shelf:
    """``PRODUCED_ID`` v1 with one hash-only and one stored aux input."""
    monkeypatch.delenv("LLM_PRESERVER_ARCHIVE", raising=False)
    built = produced_shelf(tmp_path)
    hashed = make_output(tmp_path, HASHED_NAME, b"importance matrix", subdir="inputs")
    admit_version(built, tmp_path, aux=[hashed])
    lay_stored_aux(version_path(built.root))
    return built


def aux_lines(root: Path, name: str) -> list[str]:
    result = CliRunner().invoke(app, ["show", PRODUCED_ID, str(root)])
    out = click.unstyle(result.output)
    assert result.exit_code == 0, out
    return [line for line in out.splitlines() if name in line]


def test_a_stored_aux_input_is_shown_as_stored_with_its_path(arch: Shelf) -> None:
    lines = aux_lines(arch.root, STORED_NAME)

    assert any(
        stored_rel() in line and "stored" in line and "not stored" not in line for line in lines
    ), lines


def test_a_hash_only_aux_input_beside_a_stored_one_keeps_not_stored(arch: Shelf) -> None:
    lines = aux_lines(arch.root, HASHED_NAME)

    assert any("not stored" in line for line in lines), lines
    assert not any(stored_rel(HASHED_NAME) in line for line in lines), lines


# --- License copies, under the input licenses block. ---

CARRIED_VIA = "@ns/base/v3"


@pytest.fixture
def licensed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Shelf:
    """``PRODUCED_ID`` v1 with a direct license copy and one carried through a version."""
    monkeypatch.delenv("LLM_PRESERVER_ARCHIVE", raising=False)
    built = produced_shelf(tmp_path)
    admit_version(built, tmp_path)
    lay_license_copy(version_path(built.root))
    lay_license_copy(version_path(built.root), NOTICE_REL, COPIED[NOTICE_REL], via=CARRIED_VIA)
    return built


def licenses_block(root: Path) -> list[str]:
    """The lines after the ``input licenses`` header and before the version's ``files:``."""
    result = CliRunner().invoke(app, ["show", PRODUCED_ID, str(root)])
    out = click.unstyle(result.output)
    assert result.exit_code == 0, out
    lines = out.splitlines()
    (start,) = [i for i, line in enumerate(lines) if line.strip().startswith("input licenses")]
    (end,) = [i for i, line in enumerate(lines) if line.strip() == "files:"]
    assert start < end, out
    return lines[start + 1 : end]


def test_a_direct_license_copy_is_shown_with_its_model_and_stored_path(licensed: Shelf) -> None:
    block = licenses_block(licensed.root)

    lines = [line for line in block if license_dest(LICENSE_REL) in line]
    # The stored path spells the model acme--tiny-chat; the line names it too.
    assert any(MODEL_ID in line for line in lines), block
    assert not any("via" in line for line in lines), lines


def test_a_carried_license_copy_is_shown_with_the_version_it_came_through(
    licensed: Shelf,
) -> None:
    block = licenses_block(licensed.root)

    lines = [line for line in block if license_dest(NOTICE_REL) in line]
    assert any(CARRIED_VIA in line for line in lines), block
