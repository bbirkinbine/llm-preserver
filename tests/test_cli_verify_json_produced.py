"""``verify --json``: produced versions, and which sections ``--repo`` runs (spec 0041 12).

Companion to ``test_cli_verify_json.py``, which names the contract, and
``test_cli_verify_json_sections.py``. The checks are pinned in
``test_verify_produced*.py``.

Expected red (test-first): ``verify`` refuses ``--json``.
"""

from collections.abc import Callable
from pathlib import Path

import pytest
from coverage_shapes import gguf_shard, shard_name
from json_read_shapes import SCOPE_KEYS, events_named, read_json, run_json
from lineage_shapes import FIRST, SECOND, chain
from migrate_shapes import Q4_REL
from pairing_shapes import COMPANION_ID, MODEL_ID, Shelf, corrupt_sources_json, pair, request
from pairing_shapes import supersede as replace_file
from produced_shapes import (
    OUTPUT,
    OUTPUT_REL,
    PRODUCED_ID,
    admit,
    admit_request,
    admit_version,
    make_output,
    plant_newer_record,
    produced_home,
    produced_shelf,
    unlock,
    version_path,
)

VERSION_KEYS = {
    "model_id",
    "version",
    "path",
    "integrity",
    "problems",
    "unchecked",
    "notes",
    "record_problems",
    "shard_sets",
    "acquisition_scope",
}


@pytest.fixture
def arch(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Shelf:
    """The produced shelf, nothing admitted yet."""
    monkeypatch.delenv("LLM_PRESERVER_ARCHIVE", raising=False)
    return produced_shelf(tmp_path)


@pytest.fixture
def admitted(arch: Shelf, tmp_path: Path) -> Shelf:
    """The shelf with ``PRODUCED_ID`` v1 admitted from the hub Q4 file."""
    admit_version(arch, tmp_path)
    return arch


def section_of(data: dict) -> dict:
    section: dict = data["produced"]
    assert set(section) == {"error", "versions", "strays", "os_metadata"}
    assert section["error"] is None
    assert all(set(version) == VERSION_KEYS for version in section["versions"])
    return section


def only_version(data: dict) -> dict:
    (version,) = section_of(data)["versions"]
    found: dict = version
    return found


def test_an_intact_version_is_listed_exactly(admitted: Shelf) -> None:
    envelope, events = run_json("verify", str(admitted.root))

    version = only_version(envelope["data"])
    (scope,) = version.pop("acquisition_scope")
    assert set(scope) == SCOPE_KEYS
    assert (scope["format"], scope["scope"], scope["revision"]) == ("gguf", "not-applicable", None)
    assert version == {
        "model_id": PRODUCED_ID,
        "version": 1,
        "path": str(version_path(admitted.root)),
        "integrity": "intact",
        "problems": [],
        "unchecked": [],
        "notes": [],
        "record_problems": [],
        "shard_sets": [],
    }
    section = envelope["data"]["produced"]
    assert (section["strays"], section["os_metadata"]) == ([], [])
    assert len(events_named(events, "model-start")) == 3  # two hub models and the version


def test_damage_inside_a_version_is_a_problem_naming_the_file(admitted: Shelf) -> None:
    output = version_path(admitted.root) / OUTPUT_REL
    unlock(output)
    output.write_bytes(bytes(reversed(OUTPUT)))

    data = read_json("verify", str(admitted.root), code=5)["data"]

    version = only_version(data)
    assert version["integrity"] == "problems"
    assert OUTPUT_REL in {problem["path"] for problem in version["problems"]}
    assert [model["integrity"] for model in data["models"]] == ["valid", "valid"]


def test_a_replaced_inputs_kept_copy_is_a_note_on_the_version(admitted: Shelf) -> None:
    kept = replace_file(admitted.root, MODEL_ID, Q4_REL, b"re-quantized bytes")

    version = only_version(read_json("verify", str(admitted.root))["data"])

    assert version["integrity"] == "intact"
    (note,) = version["notes"]
    assert kept in note


def test_a_missing_shard_of_a_version_is_listed_and_it_stays_intact(
    arch: Shelf, tmp_path: Path
) -> None:
    local = make_output(tmp_path, content=gguf_shard(2, 3))
    outputs = [f"{local}:{shard_name('gguf/mine', 2, 3)}"]
    admit(arch.root, admit_request(arch, local, outputs=outputs))

    version = only_version(read_json("verify", str(arch.root))["data"])

    assert version["integrity"] == "intact"
    (found,) = version["shard_sets"]
    assert (found["state"], found["archived"], found["required"]) == ("partial", 1, 3)
    assert found["missing"] == [shard_name("gguf/mine", 1, 3), shard_name("gguf/mine", 3, 3)]


def test_strays_and_os_metadata_are_listed_apart(admitted: Shelf) -> None:
    home = produced_home(admitted.root)
    (home / "v2 copy").mkdir()
    (home / ".DS_Store").write_bytes(b"finder")

    section = section_of(read_json("verify", str(admitted.root), code=5)["data"])

    assert section["strays"] == [str(home / "v2 copy")]
    assert section["os_metadata"] == [str(home / ".DS_Store")]
    assert [version["integrity"] for version in section["versions"]] == ["intact"]


def test_a_newer_version_leaves_the_one_made_from_it_not_fully_checked(
    arch: Shelf, tmp_path: Path
) -> None:
    chain(arch, tmp_path)
    plant_newer_record(version_path(arch.root, 1, FIRST))

    section = section_of(read_json("verify", str(arch.root), code=3)["data"])

    found = {version["model_id"]: version for version in section["versions"]}
    assert {name: version["integrity"] for name, version in found.items()} == {
        FIRST: "newer",
        SECOND: "not-fully-checked",
    }
    assert FIRST in " ".join(found[SECOND]["unchecked"])


def test_a_version_section_that_cannot_be_checked_says_why(admitted: Shelf) -> None:
    corrupt_sources_json(admitted.root)

    section = read_json("verify", str(admitted.root), code=1)["data"]["produced"]

    assert "sources.json" in section["error"]
    assert (section["versions"], section["strays"], section["os_metadata"]) == (None, None, None)


def test_an_interrupt_among_the_versions_keeps_the_models(
    admitted: Shelf, monkeypatch: pytest.MonkeyPatch
) -> None:
    from llm_preserver import hashing

    real = hashing.sha256_of

    def interrupted(path: Path, progress: Callable[[int], None] | None = None) -> str:
        if PRODUCED_ID in Path(path).as_posix():
            raise KeyboardInterrupt
        return real(path, progress)

    monkeypatch.setattr(hashing, "sha256_of", interrupted)

    data = read_json("verify", str(admitted.root), code=130)["data"]

    assert data["finished"] is False
    assert [model["model_id"] for model in data["models"]] == [MODEL_ID, COMPANION_ID]


@pytest.mark.parametrize("repo", [MODEL_ID, PRODUCED_ID], ids=["hub", "produced"])
def test_repo_runs_only_the_sections_it_covers(admitted: Shelf, repo: str) -> None:
    root = admitted.root
    pair(root, request(admitted))
    files = [f"v1/{OUTPUT_REL}:primary"]
    pair(root, request(admitted, model_id=PRODUCED_ID, files=files))
    hub = repo == MODEL_ID

    data = read_json("verify", str(root), "--repo", repo)["data"]

    assert data["repo"] == repo
    assert data["engine_sources"] is None
    assert [model["model_id"] for model in data["models"] or []] == ([MODEL_ID] if hub else [])
    if hub:
        assert data["produced"] is None
    else:
        assert only_version(data)["model_id"] == PRODUCED_ID
    assert [pairing["model_id"] for pairing in data["pairings"]["pairings"]] == [repo]
