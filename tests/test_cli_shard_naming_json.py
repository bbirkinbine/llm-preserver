"""``named_by`` in ``status``, ``show`` and ``verify --json`` (spec 0043 criteria 9, 11).

Which pairings name a set, and their order, is pinned in
``test_shard_naming.py``; the text is in ``test_cli_shard_naming.py``.
Other files' exact documents hold the empty list.

Every command is also run on a produced version, which a pairing calls
``@NS/NAME/v1`` and a summary ``@NS/NAME v1``.

Expected red (test-first): no shard set has ``named_by`` (AssertionError
on its keys).
"""

import shutil
from collections.abc import Callable
from pathlib import Path

import pytest
from coverage_shapes import gguf_set, gguf_shard, shard_name
from json_read_shapes import (
    SHARD_SET_KEYS,
    make_unwalkable,
    plant_unreadable_pairing,
    read_json,
)
from migrate_shapes import build_directory
from pairing_shapes import MODEL_ID, Shelf
from partly_paired_shapes import (
    BIG_ID,
    MINE,
    TABLES_ID,
    admit_part,
    copy_pairing,
    pair_most,
    pair_part,
    run,
    sharded_shelf,
)
from produced_shapes import PRODUCED_ID, admit, admit_request, make_output

COMMANDS = ["status", "show", "verify"]
NOTE = "ngram table from tables-GGUF"

each_command = pytest.mark.parametrize("command", COMMANDS)


@pytest.fixture
def arch(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Shelf:
    """A hub model with 2 of 5 shards and a produced version with 1 of 3, neither paired."""
    monkeypatch.delenv("LLM_PRESERVER_ARCHIVE", raising=False)
    shelf = sharded_shelf(tmp_path)
    admit_part(shelf, tmp_path)
    return shelf


def named_by(arch: Shelf, command: str, home: str, *, code: int = 0) -> list[dict] | None:
    """``named_by`` of ``home``'s one shard set (its v1's, for a produced id)."""
    produced = home == PRODUCED_ID
    target = [home] if command == "show" else []
    data = read_json(command, *target, str(arch.root), code=code)["data"]
    if command == "show":
        holders = [data["versions"][0] if produced else data]
    elif command == "verify" and produced:
        holders = data["produced"]["versions"]
    else:
        holders = [model for model in data["models"] if model["model_id"] == home]
    (holder,) = holders
    (shard_set,) = holder["shard_sets"]
    assert set(shard_set) == SHARD_SET_KEYS
    found: list[dict] | None = shard_set["named_by"]
    return found


@each_command
@pytest.mark.parametrize("home", [TABLES_ID, BIG_ID], ids=["partial", "complete"])
def test_a_set_lists_the_pairing_that_names_it(arch: Shelf, command: str, home: str) -> None:
    """In any state, by the model the pairing is filed under."""
    pairing_id = pair_most(arch)

    assert named_by(arch, command, home) == [{"model_id": BIG_ID, "id": pairing_id, "note": NOTE}]


@each_command
def test_a_produced_versions_set_lists_the_pairing_that_names_it(arch: Shelf, command: str) -> None:
    pairing_id = pair_part(arch)

    assert named_by(arch, command, PRODUCED_ID) == [
        {"model_id": PRODUCED_ID, "id": pairing_id, "note": None}
    ]


@each_command
def test_the_printed_pairing_is_first_and_each_note_is_as_stored(arch: Shelf, command: str) -> None:
    first = pair_most(arch, note=None)
    copy_pairing(arch, first, "2020-01-01", "one line\nand another")
    copy_pairing(arch, first, "2099-01-01", " \n ")

    found = named_by(arch, command, TABLES_ID)

    assert found == [
        {"model_id": BIG_ID, "id": "2020-01-01-llama.cpp", "note": "one line\nand another"},
        {"model_id": BIG_ID, "id": "2099-01-01-llama.cpp", "note": None},
        {"model_id": BIG_ID, "id": first, "note": None},
    ]


@each_command
def test_a_url_in_a_note_keeps_an_at_sign_after_its_host(arch: Shelf, command: str) -> None:
    note = "see https://host.test/tree/a@v1, not https://me:secret@host.test/b"
    pair_most(arch, note=note)

    (found,) = named_by(arch, command, TABLES_ID) or []

    assert found["note"] == "see https://host.test/tree/a@v1, not https://***@host.test/b"


def _unreadable(root: Path) -> None:
    plant_unreadable_pairing(root, MODEL_ID)


def _unwalkable(root: Path) -> None:
    make_unwalkable(root / "pairings")


@each_command
@pytest.mark.parametrize("home", [TABLES_ID, PRODUCED_ID], ids=["hub", "version"])
@pytest.mark.parametrize(("damage", "code"), [(_unreadable, 5), (_unwalkable, 1)])
def test_the_list_is_null_when_an_unread_pairing_could_name_the_set(
    arch: Shelf, command: str, home: str, damage: Callable[[Path], None], code: int
) -> None:
    damage(arch.root)

    assert named_by(arch, command, home, code=code if command == "verify" else 0) is None


@each_command
def test_a_pairing_that_was_read_is_listed_beside_one_that_was_not(
    arch: Shelf, command: str
) -> None:
    pairing_id = pair_most(arch)
    plant_unreadable_pairing(arch.root, MODEL_ID)

    found = named_by(arch, command, TABLES_ID, code=5 if command == "verify" else 0)

    assert found == [{"model_id": BIG_ID, "id": pairing_id, "note": NOTE}]


@pytest.mark.parametrize(("unread", "expected"), [(False, []), (True, None)])
def test_a_pairing_of_a_missing_shard_is_not_listed(
    arch: Shelf, unread: bool, expected: list[dict] | None
) -> None:
    pair_most(arch)
    shutil.rmtree(arch.root / "models" / TABLES_ID)
    only_fifth = gguf_set("gguf/XS/tables", 5, [5])
    build_directory(arch.root, TABLES_ID, [("gguf", TABLES_ID, only_fifth)])
    if unread:
        plant_unreadable_pairing(arch.root, MODEL_ID)

    assert named_by(arch, "show", TABLES_ID) == expected


def test_an_interrupted_verify_keeps_named_by_on_the_versions_it_finished(
    arch: Shelf, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from llm_preserver import hashing

    pairing_id = pair_part(arch, "why")
    local = make_output(tmp_path, "second.gguf", gguf_shard(3, 3))
    admit(
        arch.root,
        admit_request(arch, local, outputs=[f"{local}:{shard_name(MINE, 3, 3)}"]),
    )
    real = hashing.sha256_of

    def interrupted(path: Path, progress: Callable[[int], None] | None = None) -> str:
        if f"{PRODUCED_ID}/v2/" in Path(path).as_posix():
            raise KeyboardInterrupt
        return real(path, progress)

    monkeypatch.setattr(hashing, "sha256_of", interrupted)

    found = named_by(arch, "verify", PRODUCED_ID, code=130)

    assert found == [{"model_id": PRODUCED_ID, "id": pairing_id, "note": "why"}]


# --- The issue's remaining case, end to end (criterion 11). ---


def test_a_deliberate_gap_is_tied_to_its_pairing_until_the_pairing_is_gone(arch: Shelf) -> None:
    root = str(arch.root)
    facts = "gguf/XS/tables-*.gguf: 2/5 shards (split.count), missing 1-3"
    pointer = "; no pairing names it (if the gap is meant, 'pair add --note' can record why)"
    pairing_id = pair_most(arch)
    named = f"{facts}; named by pairing {BIG_ID}/{pairing_id}"

    verified, verify_out = run("verify", root)
    _, show_out = run("show", TABLES_ID, root)
    _, status_out = run("status", root)

    assert verified.exit_code == 0, verify_out
    assert f"{TABLES_ID}  valid\n  advisory: {named}\n" in verify_out
    assert f"- {named}\n  note: {NOTE}\n" in show_out
    assert "ok · 2/5 (paired)" in status_out
    in_json = [named_by(arch, command, TABLES_ID) for command in COMMANDS]
    assert in_json == [[{"model_id": BIG_ID, "id": pairing_id, "note": NOTE}]] * 3

    shutil.rmtree(arch.root / "pairings" / BIG_ID / pairing_id)

    assert f"  advisory: {facts}{pointer}\n" in run("verify", root)[1]
    assert f"- {facts}{pointer}\n" in run("show", TABLES_ID, root)[1]
    assert "(paired)" not in run("status", root)[1]
    assert [named_by(arch, command, TABLES_ID) for command in COMMANDS] == [[]] * 3
