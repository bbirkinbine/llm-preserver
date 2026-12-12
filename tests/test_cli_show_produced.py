"""``show @NAMESPACE/NAME`` prints every version (spec 0036 criterion 18, show bullet).

For each version: its recipe SHA-256, its inputs, the tool URL and
commit, the command (verbatim), its configs, its auxiliary inputs
marked "not stored", its reproducibility, the input licenses, and its
files. An ``@`` id the archive does not hold fails the way ``show``
fails for an unknown hub model (same exit code, the id named), not as
a malformed id. ``show`` has no ``--json``. Reads only.

Output is ``click.unstyle``d; nothing here counts lines.

Expected red (test-first): ``show`` refuses ``@`` ids as malformed
(``model id must look like <creator>/<model>``; behavior-level
AssertionError on the exit code or the output).
"""

from pathlib import Path

import click
import pytest
from pairing_shapes import MODEL_ID, Shelf
from produced_shapes import (
    COMMAND,
    INPUT_ARG,
    LICENSE,
    OUTPUT_REL,
    PRODUCED_ID,
    admit_version,
    produced_shelf,
)
from typer.testing import CliRunner, Result

from llm_preserver.cli import app

runner = CliRunner()
CONFIG_NAME = "merge.yaml"
AUX_NAME = "imatrix.dat"


@pytest.fixture(autouse=True)
def _no_archive_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LLM_PRESERVER_ARCHIVE", raising=False)


@pytest.fixture
def arch(tmp_path: Path) -> Shelf:
    return produced_shelf(tmp_path)


def show(root: Path, target: str) -> tuple[Result, str]:
    result = runner.invoke(app, ["show", target, str(root)])
    return result, click.unstyle(result.output)


def shown(root: Path) -> str:
    result, out = show(root, PRODUCED_ID)
    assert result.exit_code == 0, out
    return out


def full_version(arch: Shelf, tmp_path: Path) -> object:
    """Admit a version using every recipe field ``show`` prints."""
    inputs = tmp_path / "inputs"
    inputs.mkdir()
    config = inputs / CONFIG_NAME
    config.write_text("models:\n  - acme/tiny-chat\n", encoding="utf-8")
    aux = inputs / AUX_NAME
    aux.write_bytes(b"importance matrix")
    return admit_version(
        arch, tmp_path, configs=[config], aux=[aux], reproducible="nondeterministic"
    )


def test_every_version_is_shown_with_its_recipe_sha256(arch: Shelf, tmp_path: Path) -> None:
    first = admit_version(arch, tmp_path)
    second = admit_version(arch, tmp_path, command=COMMAND + " --pure")

    out = shown(arch.root)

    for result in (first, second):
        assert result.recipe_sha256 in out, out  # type: ignore[attr-defined]
    assert "v1" in out
    assert "v2" in out


@pytest.mark.parametrize(
    "expected",
    [
        pytest.param(lambda arch: [INPUT_ARG], id="inputs"),
        pytest.param(lambda arch: [arch.engine.url, arch.engine_sha], id="tool-url-and-commit"),
        pytest.param(lambda arch: [COMMAND], id="command-verbatim"),
        pytest.param(lambda arch: [CONFIG_NAME], id="configs"),
        pytest.param(lambda arch: ["nondeterministic"], id="reproducibility"),
        pytest.param(lambda arch: [OUTPUT_REL], id="files"),
    ],
)
def test_show_prints_each_recipe_field_of_a_version(
    arch: Shelf, tmp_path: Path, expected: object
) -> None:
    full_version(arch, tmp_path)

    out = shown(arch.root)

    for text in expected(arch):  # type: ignore[operator]
        assert text in out, out


def test_an_auxiliary_input_is_shown_as_not_stored(arch: Shelf, tmp_path: Path) -> None:
    full_version(arch, tmp_path)

    lines = shown(arch.root).splitlines()

    assert any(AUX_NAME in line and "not stored" in line for line in lines), lines


def test_each_input_license_is_shown_with_the_model_it_comes_from(
    arch: Shelf, tmp_path: Path
) -> None:
    full_version(arch, tmp_path)

    lines = shown(arch.root).splitlines()

    assert any(LICENSE in line and MODEL_ID in line for line in lines), lines


def test_an_unknown_produced_id_fails_as_an_unknown_model_does(arch: Shelf) -> None:
    hub, hub_out = show(arch.root, "nobody/nothing")
    produced, produced_out = show(arch.root, "@nobody/nothing")

    assert hub.exit_code != 0, hub_out
    assert produced.exit_code == hub.exit_code, produced_out
    assert "@nobody/nothing" in produced_out
    assert "must look like" not in produced_out
