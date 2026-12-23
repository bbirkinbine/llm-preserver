"""``verify`` and ``show`` name the pairing that uses a partial set (spec 0043).

Criteria 4-6, 8 and 10. Which pairings name a set, and which comes first, is
pinned in ``test_shard_naming.py``; these tests pin the exact wording and
that both commands ask about the right model. ``status`` is in
``test_cli_shard_naming_status.py`` and ``--json`` in
``test_cli_shard_naming_json.py``.

A produced version is ``@NS/NAME v1`` in a summary and ``@NS/NAME/v1`` in
a pairing. Asking with the wrong one finds no pairing and prints a false
pointer, so every command is run on a paired version too.

Expected red (test-first): no line has an ending (behavior-level
AssertionError). ``test_pairings_that_cannot_be_walked_stop_no_model_check``
pins today's behavior.
"""

import os
import re
import shutil
from collections.abc import Callable
from pathlib import Path

import pytest
from coverage_shapes import gguf_set, gguf_shard, named_files, shard_name
from json_read_shapes import make_unwalkable, plant_unreadable_pairing
from migrate_shapes import build_directory
from pairing_shapes import MODEL_ID, Shelf, pair, request, write_pairing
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
    with_roles,
)
from produced_shapes import PRODUCED_ID

TABLES = "gguf/XS/tables-*.gguf"
TABLES_FACTS = f"{TABLES}: 2/5 shards (split.count), missing 1-3"
PART = f"{MINE}-*.gguf"
PART_FACTS = f"{PART}: 1/3 shards (split.count), missing 1, 3"
POINTER = "; no pairing names it (if the gap is meant, 'pair add --note' can record why)"

VERIFIES = [("verify",), ("verify", "--quick"), ("verify", "--repo")]
READS = [*VERIFIES, ("show",)]
HOMES = [(TABLES_ID, TABLES_FACTS), (PRODUCED_ID, PART_FACTS)]

each_read = pytest.mark.parametrize("command", READS, ids=" ".join)
each_home = pytest.mark.parametrize(("home", "facts"), HOMES, ids=["hub", "version"])
verify_and_show = pytest.mark.parametrize("command", [("verify",), ("show",)], ids=" ".join)


@pytest.fixture
def arch(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Shelf:
    """A hub model with 2 of 5 shards and a produced version with 1 of 3, neither paired."""
    monkeypatch.delenv("LLM_PRESERVER_ARCHIVE", raising=False)
    shelf = sharded_shelf(tmp_path)
    admit_part(shelf, tmp_path)
    return shelf


def lines_of(arch: Shelf, command: tuple[str, ...], home: str) -> list[str]:
    """What ``command`` prints about ``home``."""
    target = [home] if command[-1] in ("--repo", "show") else []
    return run(*command, *target, str(arch.root))[1].splitlines()


def set_line(lines: list[str], name: str) -> str:
    """The one line counting the shards of the set ``name``, indentation included."""
    found = [line for line in lines if re.search(rf"(^|\s){re.escape(name)}: ", line)]
    assert len(found) == 1, "\n".join(lines)
    return found[0]


def lead(command: tuple[str, ...], home: str) -> str:
    """What stands before a set's name on its line."""
    if command[0] == "verify":
        return "  advisory: "
    return "    " if home == PRODUCED_ID else "- "


def pair_home(arch: Shelf, home: str, note: str | None = "why it is meant") -> str:
    """Pair ``home``'s archived shards; return the pairing as ``pair test`` takes it.

    The hub model's are named from another model, the version's under its own id.
    """
    if home == PRODUCED_ID:
        return f"{PRODUCED_ID}/{pair_part(arch, note)}"
    return f"{BIG_ID}/{pair_most(arch, note=note)}"


# --- A pairing names the set. ---


@each_read
@each_home
def test_a_partial_sets_line_ends_with_the_pairing_that_names_it(
    arch: Shelf, command: tuple[str, ...], home: str, facts: str
) -> None:
    full_id = pair_home(arch, home)

    line = set_line(lines_of(arch, command, home), facts.partition(":")[0])

    assert line == f"{lead(command, home)}{facts}; named by pairing {full_id}"


@verify_and_show
def test_the_newest_pairing_with_a_note_is_printed_and_the_others_counted(
    arch: Shelf, command: tuple[str, ...]
) -> None:
    first = pair_most(arch)
    copy_pairing(arch, first, "2099-01-01", "an older reason")
    copy_pairing(arch, first, "2099-01-02", "the reason")
    copy_pairing(arch, first, "2099-01-03", " \n ")

    line = set_line(lines_of(arch, command, TABLES_ID), TABLES)

    assert line.endswith(f"; named by pairing {BIG_ID}/2099-01-02-llama.cpp and 3 more")


@each_home
def test_show_prints_the_note_whole_on_the_next_line(arch: Shelf, home: str, facts: str) -> None:
    long = "x" * 300
    pair_home(arch, home, note=f"tables come from here\nsee {long}")

    lines = lines_of(arch, ("show",), home)

    at = lines.index(set_line(lines, facts.partition(":")[0]))
    indent = "      " if home == PRODUCED_ID else "  "
    assert lines[at + 1] == f"{indent}note: tables come from here see {long}"


@pytest.mark.parametrize("note", [None, " \n "], ids=["absent", "whitespace"])
def test_show_prints_no_second_line_without_a_note(arch: Shelf, note: str | None) -> None:
    full_id = pair_home(arch, TABLES_ID, note=note)

    lines = lines_of(arch, ("show",), TABLES_ID)

    line = set_line(lines, TABLES)
    assert line == f"- {TABLES_FACTS}; named by pairing {full_id}"
    assert not lines[lines.index(line) + 1].strip().startswith("note:")


def test_show_hides_a_login_in_the_note_and_keeps_a_later_at_sign(arch: Shelf) -> None:
    pair_most(arch, note="see https://host.test/tree/a@v1, not https://me:secret@host.test/b")

    out = "\n".join(lines_of(arch, ("show",), TABLES_ID))

    assert "  note: see https://host.test/tree/a@v1, not https://***@host.test/b" in out
    assert "secret" not in out


@verify_and_show
def test_a_pairing_that_was_read_is_printed_beside_one_that_was_not(
    arch: Shelf, command: tuple[str, ...]
) -> None:
    full_id = pair_home(arch, TABLES_ID)
    plant_unreadable_pairing(arch.root, MODEL_ID)

    line = set_line(lines_of(arch, command, TABLES_ID), TABLES)

    assert line.endswith(f"; named by pairing {full_id}")


# --- No pairing names the set. ---


@each_read
@each_home
def test_a_partial_set_no_pairing_names_points_to_pair_add(
    arch: Shelf, command: tuple[str, ...], home: str, facts: str
) -> None:
    line = set_line(lines_of(arch, command, home), facts.partition(":")[0])

    assert line == f"{lead(command, home)}{facts}{POINTER}"


def _unreadable(root: Path) -> None:
    plant_unreadable_pairing(root, MODEL_ID)


def _newer(root: Path) -> None:
    write_pairing(root / "pairings" / MODEL_ID / "2099-01-01-x", {"schema_version": 99})


def _unwalkable(root: Path) -> None:
    make_unwalkable(root / "pairings")


@verify_and_show
@each_home
@pytest.mark.parametrize("damage", [_unreadable, _newer, _unwalkable])
def test_the_pointer_is_left_out_when_a_pairing_could_not_be_read(
    arch: Shelf, damage: Callable[[Path], None], home: str, facts: str, command: tuple[str, ...]
) -> None:
    name = facts.partition(":")[0]
    assert set_line(lines_of(arch, command, home), name).endswith(POINTER)

    damage(arch.root)

    assert set_line(lines_of(arch, command, home), name) == f"{lead(command, home)}{facts}"


@verify_and_show
def test_a_pairing_of_a_missing_shard_gives_neither_ending(
    arch: Shelf, command: tuple[str, ...]
) -> None:
    pair_most(arch)
    assert "; named by pairing " in set_line(lines_of(arch, command, TABLES_ID), TABLES)
    shutil.rmtree(arch.root / "models" / TABLES_ID)
    only_fifth = gguf_set("gguf/XS/tables", 5, [5])
    build_directory(arch.root, TABLES_ID, [("gguf", TABLES_ID, only_fifth)])

    line = set_line(lines_of(arch, command, TABLES_ID), TABLES)

    assert line == f"{lead(command, TABLES_ID)}{TABLES}: 1/5 shards (split.count), missing 1-4"


# --- Which lines get an ending, and where. ---

MIXED_ID = "acme/mixed-GGUF"
PARTIAL = gguf_set("gguf/part", 3, [1])
MISNAMED = {shard_name("gguf/whole", n, 9): gguf_shard(n, 2) for n in (1, 2)}
UNCOUNTED = named_files([shard_name("gguf/odd", 1, 8, ".gguf_file")])


@verify_and_show
@pytest.mark.parametrize("paired", [True, False], ids=["paired", "unpaired"])
def test_only_a_partial_set_gets_an_ending(
    arch: Shelf, command: tuple[str, ...], paired: bool
) -> None:
    payloads = PARTIAL | MISNAMED | UNCOUNTED
    build_directory(arch.root, MIXED_ID, [("gguf", MIXED_ID, payloads)])
    if paired:
        pair(arch.root, request(arch, model_id=MIXED_ID, files=with_roles(payloads)))

    lines = lines_of(arch, command, MIXED_ID)

    ending = "; named by pairing " if paired else "; no pairing names it"
    assert ending in set_line(lines, "gguf/part-*.gguf")
    assert set_line(lines, "gguf/whole-*.gguf").endswith("the file names say 9")
    assert set_line(lines, "gguf/odd-*.gguf_file").endswith("is not a shard format this tool reads")


@verify_and_show
def test_the_ending_comes_after_the_lines_own_note(arch: Shelf, command: tuple[str, ...]) -> None:
    payloads = {shard_name("gguf/part", 1, 9): gguf_shard(1, 2)}
    build_directory(arch.root, MIXED_ID, [("gguf", MIXED_ID, payloads)])

    line = set_line(lines_of(arch, command, MIXED_ID), "gguf/part-*.gguf")

    assert line.endswith(f"; the file names say 9{POINTER}")


# --- The models are checked whatever state pairings/ is in (criterion 10). ---


def _locked(root: Path) -> None:
    (root / "pairings").chmod(0)


@pytest.mark.parametrize(
    "damage",
    [
        _unwalkable,
        pytest.param(
            _locked,
            marks=pytest.mark.skipif(os.geteuid() == 0, reason="root reads a mode-0 directory"),
        ),
    ],
)
def test_pairings_that_cannot_be_walked_stop_no_model_check(
    arch: Shelf, damage: Callable[[Path], None]
) -> None:
    pair_most(arch)
    damage(arch.root)
    try:
        result, out = run("verify", str(arch.root))
    finally:
        (arch.root / "pairings").chmod(0o755)

    assert result.exit_code == 1, out
    assert f"{TABLES_ID}  valid" in out.splitlines()
    assert "4 models: 4 valid" in out.splitlines()
    assert f"{PRODUCED_ID} v1  intact" in out.splitlines()
