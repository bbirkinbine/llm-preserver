"""``status --json``: the pairing of each model and the engine sources (spec 0041 criterion 12).

Companion to ``test_cli_status_json.py``, which holds the model half and
names the contract.

Expected red (test-first): ``status`` refuses ``--json``.
"""

import json
import shutil
from pathlib import Path

import pytest
from json_read_shapes import (
    invoke,
    listed_pairings,
    make_unwalkable,
    plant_unreadable_pairing,
    read_json,
)
from loadtest_shapes import plant_outcome
from pairing_shapes import (
    MODEL_ID,
    Shelf,
    corrupt_sources_json,
    model_pairings,
    pair,
    read_pairing,
    request,
    shelf,
    write_pairing,
)
from sources_shapes import is_iso_utc, plant_sync_failure, source_dir

ENGINE_KEYS = {
    "url",
    "path",
    "missing",
    "size_bytes",
    "last_synced_at",
    "sync_failed_at",
    "pin_count",
    "pairing_count",
}
TESTED = "2026-12-01T12:00:00Z"


@pytest.fixture
def arch(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Shelf:
    """Two hub models and two sources; the first model is paired on the engine."""
    monkeypatch.delenv("LLM_PRESERVER_ARCHIVE", raising=False)
    built = shelf(tmp_path)
    pair(built.root, request(built))
    return built


def status(arch: Shelf, *argv: str) -> dict:
    data: dict = read_json("status", *argv, str(arch.root))["data"]
    return data


def pairing_of(data: dict, model_id: str = MODEL_ID) -> dict:
    (model,) = [model for model in data["models"] if model["model_id"] == model_id]
    assert set(model["pairing"]) == {"state", "latest", "proven"}
    found: dict = model["pairing"]
    return found


def source_of(data: dict, url: str) -> dict:
    (source,) = [source for source in data["engine_sources"] if source["url"] == url]
    assert set(source) == ENGINE_KEYS
    found: dict = source
    return found


@pytest.mark.parametrize(
    ("argv", "models", "sources"),
    [
        (["--models"], True, False),
        (["--engines"], False, True),
        (["--models", "--engines"], True, True),
    ],
    ids=["models", "engines", "both"],
)
def test_the_half_not_asked_for_is_null(
    arch: Shelf, argv: list[str], models: bool, sources: bool
) -> None:
    data = status(arch, *argv)

    assert (data["models"] is not None, data["engine_sources"] is not None) == (models, sources)
    assert data["engine_sources_error"] is None


@pytest.mark.parametrize(("outcome", "state"), [(None, "recorded"), ("pass", "proven")])
def test_a_paired_model_names_its_latest_pairing_and_its_proven_one(
    arch: Shelf, outcome: str | None, state: str
) -> None:
    (directory,) = model_pairings(arch.root)
    if outcome is not None:
        plant_outcome(directory, outcome, TESTED)
    listed = listed_pairings(arch.root)[f"{MODEL_ID}/{directory.name}"]

    pairing = pairing_of(status(arch))

    named = {"model_id": MODEL_ID, "id": directory.name}
    assert pairing == {
        "state": state,
        "latest": {
            **named,
            "state": state,
            "closure_incomplete": False,
            "tests": listed["tests"],
        },
        "proven": named if outcome else None,
    }


def test_an_older_proven_pairing_is_named_beside_an_unproven_latest(arch: Shelf) -> None:
    (latest,) = model_pairings(arch.root)
    content = {**read_pairing(latest), "id": "old", "created_at": "2020-01-01T00:00:00Z"}
    plant_outcome(write_pairing(latest.with_name("old"), content), "pass", TESTED)

    pairing = pairing_of(status(arch))

    assert pairing["state"] == "recorded"
    assert pairing["latest"]["id"] == latest.name
    assert pairing["proven"] == {"model_id": MODEL_ID, "id": "old"}


@pytest.mark.parametrize(("newer", "state"), [(False, "unknown"), (True, "newer")])
def test_a_pairing_that_cannot_be_read_hides_which_is_latest(
    arch: Shelf, newer: bool, state: str
) -> None:
    (readable,) = model_pairings(arch.root)
    name = plant_unreadable_pairing(arch.root, MODEL_ID)
    if newer:
        write_pairing(readable.with_name(name), {**read_pairing(readable), "schema_version": 99})

    data = status(arch)

    pairing = pairing_of(data)
    assert (pairing["state"], pairing["latest"]) == (state, None)
    assert len(data["notes"]) == 1
    assert "1 pairing(s) could not be read" in data["notes"][0]


def test_unreadable_pairings_leave_states_and_counts_unknown(arch: Shelf) -> None:
    make_unwalkable(arch.root / "pairings")

    data = status(arch)

    assert pairing_of(data) == {"state": "unknown", "latest": None, "proven": None}
    assert source_of(data, arch.engine.url)["pairing_count"] is None
    assert "pairings not read" in " ".join(data["notes"])


def test_an_engine_source_reports_its_size_sync_pins_and_pairings(arch: Shelf) -> None:
    listed = json.loads(invoke("sources", "list", str(arch.root), "--json").stdout)
    (expected,) = [s for s in listed["data"]["sources"] if s["url"] == arch.engine.url]

    source = source_of(status(arch), arch.engine.url)

    assert is_iso_utc(source["last_synced_at"])
    assert source == {
        "url": arch.engine.url,
        "path": str(source_dir(arch.root, arch.engine)),
        "missing": False,
        "size_bytes": expected["size_bytes"],
        "last_synced_at": expected["last_synced_at"],
        "sync_failed_at": None,
        "pin_count": 1,
        "pairing_count": 1,
    }


def test_a_missing_never_synced_source_has_no_size(arch: Shelf) -> None:
    shutil.rmtree(source_dir(arch.root, arch.dep))
    plant_sync_failure(arch.root, arch.dep.url, at=TESTED, error="unreachable", synced_at=None)

    source = source_of(status(arch), arch.dep.url)

    assert (source["missing"], source["size_bytes"]) == (True, None)
    assert (source["last_synced_at"], source["sync_failed_at"]) == (None, TESTED)
    assert (source["pin_count"], source["pairing_count"]) == (0, 0)


def test_an_unreadable_sources_json_is_a_reason_and_not_a_failure(arch: Shelf) -> None:
    corrupt_sources_json(arch.root)

    data = status(arch)

    assert data["engine_sources"] is None
    assert "sources.json" in data["engine_sources_error"]
    assert [model["model_id"] for model in data["models"]] == [MODEL_ID, "other/tiny-chat-GGUF"]
