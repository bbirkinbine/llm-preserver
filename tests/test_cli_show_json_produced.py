"""``show @NAMESPACE/NAME --json`` (spec 0041 criterion 12, ``kind: "produced"``).

Companion to ``test_cli_show_json.py``, which names the contract. The
lineage walk's rules are pinned in ``test_produced_chain_walk*.py``; these
tests pin that its tree and verdict reach the document.

Expected red (test-first): ``show`` refuses ``--json``.
"""

from collections.abc import Callable
from pathlib import Path

import pytest
from coverage_shapes import gguf_shard, shard_name
from json_read_shapes import (
    SCOPE_KEYS,
    as_listed,
    listed_pairings,
    make_unwalkable,
    plant_unreadable_pairing,
    read_json,
    refused,
)
from lineage_shapes import FIRST, SECOND, THIRD, chain, diamond, hub_dir, set_hub_provenance
from migrate_shapes import Q4_REL
from pairing_shapes import MODEL_ID, Shelf, pair, request
from produced_shapes import (
    INPUT_ARG,
    OUTPUT_REL,
    PRODUCED_ID,
    admit,
    admit_request,
    admit_version,
    make_output,
    plant_newer_recipe,
    plant_newer_record,
    produced_shelf,
    read_recipe,
    read_record,
    unlock,
    version_path,
)

PRODUCED_KEYS = {"kind", "archive", "model_id", "versions", "unread_pairings", "notes"}
ONLY_WHEN_READABLE = {"record", "recipe_sha256", "recipe", "lineage"}
VERSION_KEYS = ONLY_WHEN_READABLE | {
    *("version", "path", "state", "error", "integrity", "pairings"),
    *("record_problems", "shard_sets", "acquisition_scope"),
}
LINEAGE_KEYS = {
    "verdict",
    "steps",
    "roots",
    "unverified_roots",
    "problems",
    "unchecked",
    "inputs",
}
INPUT_KEYS = {
    "kind",
    "model_id",
    "version",
    "path",
    "hub_verified",
    "provenance",
    "problems",
    "unchecked",
    "notes",
    "see_above",
    "inputs",
}


@pytest.fixture
def arch(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Shelf:
    monkeypatch.delenv("LLM_PRESERVER_ARCHIVE", raising=False)
    return produced_shelf(tmp_path)


def show(root: Path, produced_id: str = PRODUCED_ID) -> dict:
    data: dict = read_json("show", produced_id, str(root))["data"]
    assert set(data) == PRODUCED_KEYS
    assert (data["kind"], data["model_id"]) == ("produced", produced_id)
    assert all(set(version) == VERSION_KEYS for version in data["versions"])
    return data


def lineage(root: Path, produced_id: str) -> dict:
    (version,) = show(root, produced_id)["versions"]
    found: dict = version["lineage"]
    assert set(found) == LINEAGE_KEYS
    return found


def edge(kind: str, model_id: str, version: int | None, path: str, **fields: object) -> dict:
    """One lineage input with nothing to say beyond ``fields``."""
    quiet = {"hub_verified": None, "provenance": None, "problems": [], "unchecked": [], "notes": []}
    named = {"kind": kind, "model_id": model_id, "version": version, "path": path}
    return {**named, **quiet, "see_above": False, "inputs": [], **fields}


ROOT = edge("hub", MODEL_ID, None, Q4_REL, hub_verified=False)


def test_a_version_carries_its_record_recipe_and_where_it_is(arch: Shelf, tmp_path: Path) -> None:
    admit_version(arch, tmp_path)
    directory = version_path(arch.root)

    data = show(arch.root)

    assert data["archive"] == str(arch.root)
    assert (data["unread_pairings"], data["notes"]) == ([], [])
    (version,) = data["versions"]
    assert (version["version"], version["path"]) == (1, str(directory))
    assert (version["state"], version["error"]) == ("readable", None)
    assert (version["integrity"], version["record_problems"]) == ("not-checked", [])
    assert version["record"] == read_record(directory)
    assert version["recipe"] == read_recipe(directory)
    assert version["recipe_sha256"] == read_record(directory)["produced"]["recipe_sha256"]
    assert (version["shard_sets"], version["pairings"]) == ([], [])
    (scope,) = version["acquisition_scope"]
    assert set(scope) == SCOPE_KEYS
    assert (scope["scope"], scope["revision"]) == ("not-applicable", None)


def test_a_version_lacking_shards_names_them(arch: Shelf, tmp_path: Path) -> None:
    local = make_output(tmp_path, content=gguf_shard(2, 3))
    outputs = [f"{local}:{shard_name('gguf/mine', 2, 3)}"]
    admit(arch.root, admit_request(arch, local, outputs=outputs))

    (version,) = show(arch.root)["versions"]

    (found,) = version["shard_sets"]
    assert (found["state"], found["required"]) == ("partial", 3)
    assert found["missing"] == [shard_name("gguf/mine", 1, 3), shard_name("gguf/mine", 3, 3)]


def test_the_lineage_is_the_tree_back_to_the_hub_file(arch: Shelf, tmp_path: Path) -> None:
    chain(arch, tmp_path)

    found = lineage(arch.root, SECOND)

    assert found == {
        "verdict": "not-hub-verified",
        "steps": 2,
        "roots": [INPUT_ARG],
        "unverified_roots": [INPUT_ARG],
        "problems": [],
        "unchecked": [],
        "inputs": [edge("produced", FIRST, 1, OUTPUT_REL, inputs=[ROOT])],
    }


def test_a_version_met_twice_is_expanded_once(arch: Shelf, tmp_path: Path) -> None:
    diamond(arch, tmp_path)

    first, second = lineage(arch.root, THIRD)["inputs"]

    assert first == edge("produced", FIRST, 1, OUTPUT_REL, inputs=[ROOT])
    assert second["inputs"] == [edge("produced", FIRST, 1, OUTPUT_REL, see_above=True)]


def _verify_root(root: Path) -> None:
    set_hub_provenance(root, Q4_REL, "verified")


def _remove_root(root: Path) -> None:
    (hub_dir(root) / Q4_REL).unlink()


def _newer_input(root: Path) -> None:
    plant_newer_recipe(version_path(root, 1, FIRST))


@pytest.mark.parametrize(
    ("change", "verdict", "hub_verified", "filled"),
    [
        (_verify_root, "unbroken", True, None),
        (_remove_root, "broken", None, "problems"),
        (_newer_input, "not-fully-checked", None, "unchecked"),
    ],
    ids=["unbroken", "broken", "not-fully-checked"],
)
def test_the_verdict_comes_with_the_input_that_decided_it(
    arch: Shelf,
    tmp_path: Path,
    change: Callable[[Path], None],
    verdict: str,
    hub_verified: bool | None,
    filled: str | None,
) -> None:
    chain(arch, tmp_path)
    change(arch.root)

    found = lineage(arch.root, SECOND)

    assert found["verdict"] == verdict
    assert found["unverified_roots"] == []
    assert found["roots"] == ([INPUT_ARG] if hub_verified else [])
    (deciding,) = found["inputs"]
    while deciding["inputs"]:
        (deciding,) = deciding["inputs"]
    assert set(deciding) == INPUT_KEYS
    assert deciding["hub_verified"] is hub_verified
    assert [key for key in ("problems", "unchecked", "notes") if deciding[key]] == (
        [filled] if filled else []
    )


def _unreadable_recipe(version_dir: Path) -> None:
    recipe = version_dir / "recipe" / "recipe.json"
    unlock(recipe)
    recipe.write_text("{not json", encoding="utf-8")


@pytest.mark.parametrize(
    ("damage", "state"),
    [
        (plant_newer_record, "newer"),
        (plant_newer_recipe, "newer"),
        (_unreadable_recipe, "unreadable"),
    ],
    ids=["newer-record", "newer-recipe", "unreadable-recipe"],
)
def test_a_version_that_cannot_be_read_says_why_beside_one_that_can(
    arch: Shelf, tmp_path: Path, damage: Callable[[Path], None], state: str
) -> None:
    admit_version(arch, tmp_path)
    admit_version(arch, tmp_path, content=b"a second admission")
    damage(version_path(arch.root))

    unread, readable = show(arch.root)["versions"]

    assert (unread["version"], unread["state"]) == (1, state)
    assert unread["error"]
    assert (unread["integrity"], unread["pairings"]) == ("not-checked", [])
    assert {key: unread[key] for key in ONLY_WHEN_READABLE} == dict.fromkeys(ONLY_WHEN_READABLE)
    assert (readable["version"], readable["state"]) == (2, "readable")


def test_pairings_sit_under_the_version_they_use(arch: Shelf, tmp_path: Path) -> None:
    admit_version(arch, tmp_path)
    admit_version(arch, tmp_path, content=b"a second admission")
    own = pair(arch.root, request(arch, model_id=PRODUCED_ID, files=[f"v1/{OUTPUT_REL}:primary"]))
    broken = plant_unreadable_pairing(arch.root, PRODUCED_ID)
    listed = listed_pairings(arch.root)
    own_key = f"{PRODUCED_ID}/{own.id}"  # type: ignore[attr-defined]

    data = show(arch.root)

    assert [as_listed(version["pairings"]) for version in data["versions"]] == [
        {own_key: listed[own_key]},
        {},
    ]
    assert data["versions"][0]["pairings"][0]["partly_paired_sets"] == []
    assert data["unread_pairings"][0]["partly_paired_sets"] is None
    assert as_listed(data["unread_pairings"]) == {
        f"{PRODUCED_ID}/{broken}": listed[f"{PRODUCED_ID}/{broken}"]
    }
    assert "1 pairing(s) could not be read" in " ".join(data["notes"])


def test_unreadable_pairings_are_null_under_every_version(arch: Shelf, tmp_path: Path) -> None:
    admit_version(arch, tmp_path)
    make_unwalkable(arch.root / "pairings")

    data = show(arch.root)

    assert [version["pairings"] for version in data["versions"]] == [None]
    assert data["unread_pairings"] is None


@pytest.mark.parametrize("target", ["@nobody/nothing", "@no-name"], ids=["unknown", "malformed"])
def test_an_id_that_cannot_be_shown_is_an_envelope_naming_it(arch: Shelf, target: str) -> None:
    envelope = refused("show", target, str(arch.root))

    assert target in envelope["message"]
    assert envelope["next"] == []
