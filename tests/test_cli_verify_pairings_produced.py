"""``verify`` on a hub pairing whose produced companion needs a newer reader (spec 0037).

Review round 2: the companion's version was only a note, so the
pairing read ``intact`` and ``verify --repo <hub id>`` exited 0 without
having checked that file. Now the pairing prints ``not fully checked``
(the reason on an indented ``not checked:`` line), the summary does not
count it intact, and ``verify`` exits 3, as for a pinned commit git
cannot check. The per-pairing rule is pinned in
``test_verify_pairings_produced.py``.

Expected red (test-first): behavior-level AssertionError on the exit
code (0) and the pairing's verdict (``intact``).
"""

from pathlib import Path

import click
import pytest
from migrate_shapes import Q4_REL
from pairing_shapes import MODEL_ID, Shelf, pair, request, shelf
from produced_shapes import (
    OUTPUT_REL,
    PRODUCED_ID,
    admit,
    admit_request,
    make_output,
    plant_newer_recipe,
    version_path,
)
from typer.testing import CliRunner

from llm_preserver.cli import app

runner = CliRunner()


@pytest.fixture
def arch(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Shelf:
    monkeypatch.delenv("LLM_PRESERVER_ARCHIVE", raising=False)
    return shelf(tmp_path)


def test_a_hub_pairing_whose_produced_companion_needs_a_newer_reader_exits_three(
    arch: Shelf, tmp_path: Path
) -> None:
    admit(arch.root, admit_request(arch, make_output(tmp_path)))
    paired = pair(
        arch.root,
        request(arch, files=[f"{Q4_REL}:primary", f"{PRODUCED_ID}/v1/{OUTPUT_REL}:draft"]),
    )
    plant_newer_recipe(version_path(arch.root))

    # --repo skips the engine-source audit, so the exit is the pairings'.
    result = runner.invoke(app, ["verify", str(arch.root), "--repo", MODEL_ID, "--quick"])
    out = click.unstyle(result.output)

    assert result.exit_code == 3, out
    lines = out.splitlines()
    assert "1 pairing(s): 0 intact, 1 not fully checked" in lines, out
    (line,) = [line for line in lines if line.startswith(f"pairing {MODEL_ID} {paired.id} ")]  # type: ignore[attr-defined]
    assert "not fully checked" in line, out
    assert "intact" not in line, out
    assert any(
        text.strip().startswith("not checked:") and PRODUCED_ID in text and "newer reader" in text
        for text in lines
    ), out
