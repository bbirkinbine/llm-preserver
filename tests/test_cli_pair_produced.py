"""CLI wiring for ``pair add`` and ``pair list`` on a produced id (spec 0037 1, 4, 7).

The rules are pinned at the library level (``test_pairings_produced*.py``,
``test_pairings_model_produced.py``); these tests check only that
``pair add @NAMESPACE/NAME --file v<N>/PATH:ROLE`` reaches them and that
its ``--json`` ``data.pairing`` carries each produced file's ``version``
pin, and that ``pair list @NAMESPACE/NAME`` filters to the pairings
filed under that id, inlining the same pins. Replaces spec 0036's
"``pair add`` refuses a produced file at exit 2" test.

``pair add --plan`` text names each produced version's recipe pin once
(criterion 11), as ``PAIRING.md`` does; a hub-only plan has no
``version:`` line.

Output is ``click.unstyle``d before substring asserts.

Expected red (test-first): ``pair add`` exits 2 on a produced id today,
and ``pair list`` refuses an ``@`` MODEL_ID at exit 2 (behavior-level
AssertionErrors on the exit code); the list test's setup pairing is
refused by ``add_pairing`` (``PairingRefusedError``).
"""

import json
from collections.abc import Callable
from pathlib import Path

import click
import pytest
from migrate_shapes import Q4_REL
from pairing_shapes import MODEL_ID, Shelf, model_pairings, pair, read_pairing, request, shelf
from produced_shapes import (
    OUTPUT_REL,
    PRODUCED_ID,
    admit,
    admit_request,
    make_output,
    read_record,
    version_path,
)
from sources_shapes import file_policy
from typer.testing import CliRunner, Result

from llm_preserver.cli import app

runner = CliRunner()
OWN_FILE = f"v1/{OUTPUT_REL}"


@pytest.fixture
def cli(monkeypatch: pytest.MonkeyPatch) -> Callable[..., Result]:
    """``llm-preserver pair <argv>`` under the test ``file://`` policy."""
    monkeypatch.delenv("LLM_PRESERVER_ARCHIVE", raising=False)

    def invoke(*argv: str) -> Result:
        monkeypatch.setattr("llm_preserver.cli.sources_cmd.URL_POLICY", file_policy())
        return runner.invoke(app, ["pair", *argv])

    return invoke


@pytest.fixture
def arch(tmp_path: Path) -> Shelf:
    """The pairings shelf with ``PRODUCED_ID`` v1 admitted from its Q4."""
    shelved = shelf(tmp_path)
    admit(shelved.root, admit_request(shelved, make_output(tmp_path)))
    return shelved


def envelope(result: Result) -> dict:
    loaded: dict = json.loads(result.stdout)
    return loaded


def test_pair_add_records_a_produced_model_with_its_version_pin_in_json(
    cli: Callable[..., Result], arch: Shelf
) -> None:
    result = cli(
        "add",
        PRODUCED_ID,
        "--engine",
        arch.engine.url,
        "--commit",
        arch.engine_sha,
        "--file",
        f"{OWN_FILE}:primary",
        str(arch.root),
        "--json",
    )

    assert result.exit_code == 0, click.unstyle(result.output)
    data = envelope(result)["data"]
    (directory,) = model_pairings(arch.root, PRODUCED_ID)
    assert (data["model_id"], data["id"]) == (PRODUCED_ID, directory.name)
    (paired,) = data["pairing"]["files"]
    assert paired["ref"]["target"] == f"{PRODUCED_ID}/{OWN_FILE}"
    assert paired["version"]["target"] == f"{PRODUCED_ID}/v1"
    assert paired["version"] == read_pairing(directory)["files"][0]["version"]


def test_pair_list_filters_by_a_produced_id_and_inlines_its_version_pins(
    cli: Callable[..., Result], arch: Shelf
) -> None:
    pair(arch.root, request(arch, model_id=PRODUCED_ID, files=[f"{OWN_FILE}:primary"]))
    pair(arch.root, request(arch, files=[f"{Q4_REL}:primary"]))
    (directory,) = model_pairings(arch.root, PRODUCED_ID)

    result = cli("list", PRODUCED_ID, str(arch.root), "--json")

    assert result.exit_code == 0, click.unstyle(result.output)
    (entry,) = envelope(result)["data"]["pairings"]
    assert (entry["model_id"], entry["id"], entry["state"]) == (
        PRODUCED_ID,
        directory.name,
        "recorded",
    )
    assert entry["pairing"]["files"][0]["version"] == read_pairing(directory)["files"][0]["version"]
    assert entry["pairing"]["files"][0]["version"]["target"] == f"{PRODUCED_ID}/v1"


SECOND_REL = "gguf/tiny-chat-mine-Q5_K_M.gguf"


def test_pair_add_plan_text_shows_each_produced_version_pin_once(
    cli: Callable[..., Result], tmp_path: Path
) -> None:
    arch = shelf(tmp_path)
    first = make_output(tmp_path, name="a.gguf")
    second = make_output(tmp_path, name="b.gguf", content=b"my own q5 weight bytes")
    outputs = [f"{first}:{OUTPUT_REL}", f"{second}:{SECOND_REL}"]
    admit(arch.root, admit_request(arch, first, outputs=outputs))
    pin = read_record(version_path(arch.root))["produced"]["recipe_sha256"]

    result = cli(
        "add",
        PRODUCED_ID,
        "--engine",
        arch.engine.url,
        "--commit",
        arch.engine_sha,
        "--file",
        f"{OWN_FILE}:primary",
        "--file",
        f"v1/{SECOND_REL}:draft",
        str(arch.root),
        "--plan",
    )

    out = click.unstyle(result.output)
    assert result.exit_code == 0, out
    assert out.count(f"  version: {PRODUCED_ID}/v1 @ {pin}\n") == 1
    assert f"  primary: {PRODUCED_ID}/{OWN_FILE}" in out
    assert not (arch.root / "pairings").exists()


def test_pair_add_plan_text_of_hub_files_has_no_version_line(
    cli: Callable[..., Result], arch: Shelf
) -> None:
    result = cli(
        "add",
        MODEL_ID,
        "--engine",
        arch.engine.url,
        "--commit",
        arch.engine_sha,
        "--file",
        f"{Q4_REL}:primary",
        str(arch.root),
        "--plan",
    )

    out = click.unstyle(result.output)
    assert result.exit_code == 0, out
    body = [line for line in out.splitlines() if line.startswith("  ")]
    assert body == [
        f"  engine: {arch.engine.url} @ {arch.engine_sha}",
        f"  primary: {MODEL_ID}/{Q4_REL}",
    ]
