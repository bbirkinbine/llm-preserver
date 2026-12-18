"""``show @NAMESPACE/NAME`` prints every version (spec 0036 criterion 18, show bullet).

For each version: its recipe SHA-256, its inputs, the tool URL and
commit, the command (verbatim), its configs, its auxiliary inputs
marked "not stored", its reproducibility, the input licenses, and its
files. An ``@`` id the archive does not hold fails the way ``show``
fails for an unknown hub model (same exit code, the id named), not as
a malformed id. ``--json`` is pinned in ``test_cli_show_json_produced.py``.
Reads only.

Spec 0037 criterion 8: under each version, ``show`` lists the pairings
that use a file of that version (filed under the produced id, or under
a hub model that pairs it as a companion), each with its state
(``recorded`` / ``proven``); a pairing filed under the id that cannot
be read is listed as ``unknown``. "Under a version" is pinned as: the
pairing's line sits between that version's ``## v<N>`` heading and the
next one.

Output is ``click.unstyle``d; nothing here counts lines.

Expected red (test-first): spec 0036's ``show`` refused ``@`` ids as
malformed; spec 0037's version sections list no pairings
(behavior-level AssertionError on the exit code or the output).
"""

from pathlib import Path

import click
import pytest
from loadtest_shapes import plant_outcome
from migrate_shapes import Q4_REL
from pairing_shapes import MODEL_ID, Shelf, model_pairings, pair, request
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


# --- Spec 0037 criterion 8: the pairings under each version. ---


def section(out: str, version: int) -> list[str]:
    """The lines from ``## v<version>`` up to the next ``## `` heading."""
    lines = out.splitlines()
    start = lines.index(f"## v{version}")
    following = [i for i, line in enumerate(lines) if i > start and line.startswith("## ")]
    return lines[start : following[0] if following else len(lines)]


def two_versions(arch: Shelf, tmp_path: Path) -> None:
    admit_version(arch, tmp_path)
    admit_version(arch, tmp_path, content=b"a second admission")


@pytest.mark.parametrize(("outcome", "state"), [(None, "recorded"), ("pass", "proven")])
def test_a_version_lists_the_pairings_filed_under_the_id_that_use_it_with_their_state(
    arch: Shelf, tmp_path: Path, outcome: str | None, state: str
) -> None:
    two_versions(arch, tmp_path)
    paired = pair(
        arch.root, request(arch, model_id=PRODUCED_ID, files=[f"v1/{OUTPUT_REL}:primary"])
    )
    if outcome is not None:
        plant_outcome(model_pairings(arch.root, PRODUCED_ID)[0], outcome, "2026-12-01T12:00:00Z")

    out = shown(arch.root)

    pairing_id = paired.id  # type: ignore[attr-defined]
    assert any(pairing_id in line and state in line for line in section(out, 1)), out
    assert not any(pairing_id in line for line in section(out, 2)), out


def test_a_version_lists_a_hub_pairing_that_uses_it_as_a_companion(
    arch: Shelf, tmp_path: Path
) -> None:
    two_versions(arch, tmp_path)
    companion = f"{PRODUCED_ID}/v2/{OUTPUT_REL}"
    paired = pair(arch.root, request(arch, files=[f"{Q4_REL}:primary", f"{companion}:draft"]))

    out = shown(arch.root)

    pairing_id = paired.id  # type: ignore[attr-defined]
    assert any(pairing_id in line and "recorded" in line for line in section(out, 2)), out
    assert not any(pairing_id in line for line in section(out, 1)), out


def test_an_unreadable_pairing_filed_under_the_id_is_listed_as_unknown(
    arch: Shelf, tmp_path: Path
) -> None:
    admit_version(arch, tmp_path)
    broken = arch.root / "pairings" / PRODUCED_ID / "2099-01-01-llama.cpp"
    broken.mkdir(parents=True)
    (broken / "pairing.json").write_text("{not json", encoding="utf-8")

    out = shown(arch.root)

    assert any(broken.name in line and "unknown" in line for line in out.splitlines()), out
