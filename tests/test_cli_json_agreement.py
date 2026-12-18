"""The read commands' JSON says one thing the same way everywhere (spec 0041 D11-D15).

A quick run never claims more than it checked, a problem is an object with
a ``path`` and a ``detail``, a version's record reads alike in ``status``,
``show`` and ``verify``, and a stored recipe comes out as it was stored.
"""

import json
from collections.abc import Callable
from pathlib import Path

import pytest
from json_read_shapes import invoke, read_json
from lineage_shapes import hub_dir, set_hub_provenance
from pairing_shapes import MODEL_ID, Q4_REL, Shelf
from produced_shapes import (
    OUTPUT_REL,
    PRODUCED_ID,
    admit_version,
    plant_newer_recipe,
    plant_newer_record,
    produced_shelf,
    rewrite_recipe,
    unlock,
    version_path,
)

FACTS = ("record_problems", "shard_sets", "acquisition_scope")
INPUT = f"{MODEL_ID}/{Q4_REL}"


@pytest.fixture
def arch(tmp_path: Path) -> Shelf:
    """The pairings shelf with one produced version."""
    shelf = produced_shelf(tmp_path)
    admit_version(shelf, tmp_path)
    return shelf


def test_a_quick_run_says_complete_and_what_it_skipped(arch: Shelf) -> None:
    quick = read_json("verify", str(arch.root), "--quick")["data"]
    full = read_json("verify", str(arch.root))["data"]

    assert [version["integrity"] for version in quick["produced"]["versions"]] == ["complete"]
    assert {source["integrity"] for source in quick["engine_sources"]["sources"]} == {"complete"}
    assert len(quick["notes"]) == 2
    assert "hashes were not checked" in quick["notes"][0]
    assert "git fsck was skipped" in quick["notes"][1]
    assert [version["integrity"] for version in full["produced"]["versions"]] == ["intact"]
    assert {source["integrity"] for source in full["engine_sources"]["sources"]} == {"intact"}
    assert full["notes"] == []


def test_a_version_problem_names_its_file_apart_from_the_detail(arch: Shelf) -> None:
    output = version_path(arch.root) / OUTPUT_REL
    unlock(output)
    output.write_bytes(b"not what was admitted")
    (hub_dir(arch.root) / Q4_REL).unlink()

    data = read_json("verify", str(arch.root), code=5)["data"]

    problems = data["produced"]["versions"][0]["problems"]
    assert all(set(problem) == {"path", "detail"} for problem in problems)
    by_path = {problem["path"]: problem["detail"] for problem in problems}
    assert set(by_path) == {OUTPUT_REL, INPUT}
    assert not by_path[OUTPUT_REL].startswith(OUTPUT_REL)
    assert "not on disk" in by_path[INPUT]


def test_a_problem_about_no_file_has_a_null_path(arch: Shelf) -> None:
    recipe = json.loads((version_path(arch.root) / "recipe" / "recipe.json").read_text())
    rewrite_recipe(version_path(arch.root), tool={**recipe["tool"], "pin": "0" * 40})

    version = read_json("verify", str(arch.root), code=5)["data"]["produced"]["versions"][0]

    assert [problem["path"] for problem in version["problems"]] == [None]
    assert "tool commit" in version["problems"][0]["detail"]


@pytest.mark.parametrize(
    "damage", [plant_newer_record, plant_newer_recipe], ids=["record", "recipe"]
)
def test_a_newer_version_has_the_same_record_facts_in_every_command(
    arch: Shelf, damage: Callable[[Path], None]
) -> None:
    damage(version_path(arch.root))
    root = str(arch.root)

    rows = read_json("status", root)["data"]["models"]
    (status,) = [row for row in rows if row["version"] == 1]
    shown = read_json("show", PRODUCED_ID, root)["data"]["versions"][0]
    verified = read_json("verify", root, code=1)["data"]["produced"]["versions"][0]

    assert (shown["state"], verified["integrity"]) == ("newer", "newer")
    assert status["record_problems"] is not None
    for other in (shown, verified):
        assert {key: other[key] for key in FACTS} == {key: status[key] for key in FACTS}


@pytest.mark.parametrize("provenance", ["hashed-locally", "unverified", None])
def test_a_root_that_is_not_hub_verified_says_what_it_is(
    arch: Shelf, provenance: str | None
) -> None:
    set_hub_provenance(arch.root, Q4_REL, provenance)

    (edge,) = read_json("show", PRODUCED_ID, str(arch.root))["data"]["versions"][0]["lineage"][
        "inputs"
    ]

    assert (edge["hub_verified"], edge["provenance"]) == (False, provenance)


def test_a_stored_recipe_keeps_its_urls_but_never_a_login(arch: Shelf) -> None:
    command = (
        "pip install git+https://github.com/o/r.git@0123abc\n"
        "curl https://alice:s3cret@example.test/file"
    )
    rewrite_recipe(version_path(arch.root), command=command, note="see https://x.test/tree/a@v1")

    recipe = read_json("show", PRODUCED_ID, str(arch.root))["data"]["versions"][0]["recipe"]

    assert recipe["command"] == command.replace("alice:s3cret", "***")
    assert recipe["note"] == "see https://x.test/tree/a@v1"


def test_a_hostile_file_name_is_cleaned_for_the_terminal_and_kept_in_json(arch: Shelf) -> None:
    hostile = "gguf/evil\x1b[2J\nmodel fake valid"
    (version_path(arch.root) / hostile).write_bytes(b"x")

    text = invoke("verify", str(arch.root))
    version = read_json("verify", str(arch.root), code=5)["data"]["produced"]["versions"][0]

    assert "\x1b[2J" not in text.output
    assert "\nmodel fake valid" not in text.output
    assert [problem["path"] for problem in version["problems"]] == [hostile]
