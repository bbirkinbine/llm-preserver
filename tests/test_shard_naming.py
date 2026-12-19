"""Which pairings name a shard set, and in what order (spec 0043 criteria 1-3, 6, 9).

Pinned through ``llm_preserver.pairings.naming.naming_of``, over small
hand-built sets and indexes. How a set is derived is in
``test_coverage_*.py``; what the commands print for the answer is in
``test_cli_shard_naming.py`` and ``test_cli_shard_naming_json.py``.
"""

from dataclasses import replace
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest
from partly_paired_shapes import BIG_ID, TABLES_ID, pair_most, sharded_shelf

from llm_preserver.coverage import ShardSet, shard_sets_of
from llm_preserver.pairings.index import (
    IndexedPairing,
    PairingIndex,
    UnreadablePairing,
    scan_pairings,
)
from llm_preserver.pairings.models import PairedFile, PairingFile
from llm_preserver.records import load_record
from llm_preserver.references import Reference

HOME = "acme/tables"
VERSION = "@acme/tables-q4/v1"
OTHER_FILE = "gguf/mmproj.gguf"
NOON = datetime(2026, 12, 1, 12, tzinfo=UTC)
PLUS_THREE = timezone(timedelta(hours=3))


def shard(number: int, total: int = 5) -> str:
    return f"gguf/tables-{number:05d}-of-{total:05d}.gguf"


TWO_OF_FIVE = ShardSet(
    name="gguf/tables-*.gguf",
    state="partial",
    source="gguf-split-count",
    required=5,
    archived=2,
    missing=(shard(1), shard(2), shard(3)),
    held=((shard(4),), (shard(5),)),
)
COMPLETE = ShardSet(
    "gguf/tables-*.gguf", "complete", "filename", 2, 2, held=((shard(4),), (shard(5),))
)
UNRECOGNIZED = ShardSet(
    "gguf/tables-*.gguf", "unrecognized", None, None, 2, held=((shard(4),), (shard(5),))
)


def reference(kind: str, target: str, pin: str) -> Reference:
    return Reference(kind=kind, target=target, pin=pin, target_schema_version=2)  # type: ignore[arg-type]


def paired_file(home: str, path: str, role: str) -> PairedFile:
    version = reference("produced", home, "c" * 64) if home.startswith("@") else None
    ref = reference("model-file", f"{home}/{path}", "a" * 64)
    return PairedFile(role=role, ref=ref, version=version)  # type: ignore[arg-type]


def pairing(
    *paths: str,
    home: str = HOME,
    pairing_id: str = "2026-12-01-engine",
    created_at: datetime = NOON,
    note: str | None = None,
) -> IndexedPairing:
    """A pairing naming ``paths`` of ``home``, filed under some other model."""
    roles = ["primary", *["other"] * len(paths)]
    content = PairingFile(
        schema_version=2,
        id=pairing_id,
        model_id="acme/filed-here",
        created_at=created_at,
        engine=reference("commit", "https://example.test/acme/engine", "b" * 40),
        files=[paired_file(home, path, role) for path, role in zip(paths, roles, strict=False)],
        note=note,
    )
    where = Path("pairings/acme/filed-here") / pairing_id
    return IndexedPairing("acme/filed-here", pairing_id, where, content, None)


def unread(*, newer: bool) -> PairingIndex:
    """An index whose one entry, filed under an unrelated model, could not be read."""
    entry = UnreadablePairing("zeta/other", "2026-12-09-x", Path("x"), "why", newer=newer)
    if newer:
        return PairingIndex(newer=[entry], scanned=[entry])
    return PairingIndex(unreadable=[entry], scanned=[entry])


def naming(*pairings: IndexedPairing, home: str = HOME, shard_set: ShardSet = TWO_OF_FIVE):
    from llm_preserver.pairings.naming import naming_of

    index = PairingIndex(pairings=list(pairings), scanned=list(pairings))
    return naming_of(index, home, shard_set)


# --- Which pairings name a set. ---


@pytest.mark.parametrize(
    "paths",
    [[shard(4), shard(5)], [shard(5)], [OTHER_FILE, shard(4)]],
    ids=["every-archived-shard", "one-of-them", "beside-another-file"],
)
def test_a_pairing_of_an_archived_shard_names_the_set(paths: list[str]) -> None:
    found = pairing(*paths)

    result = naming(found)

    assert result.pairings == (found,)
    assert (result.names_missing, result.all_read, result.certain_none) == (False, True, False)


@pytest.mark.parametrize(
    "other",
    [pairing(OTHER_FILE), pairing(shard(4), home="acme/elsewhere"), pairing(shard(9))],
    ids=["another-file", "the-same-path-in-another-model", "a-shard-the-set-does-not-need"],
)
def test_a_pairing_of_anything_else_does_not_name_the_set(other: IndexedPairing) -> None:
    result = naming(other)

    assert (result.pairings, result.names_missing) == ((), False)
    assert (result.all_read, result.certain_none) == (True, True)


@pytest.mark.parametrize("paths", [[shard(4), shard(5), shard(1)], [shard(1)]])
def test_a_pairing_of_a_missing_shard_does_not_count_but_is_known(paths: list[str]) -> None:
    result = naming(pairing(*paths))

    assert (result.pairings, result.names_missing) == ((), True)
    assert result.certain_none is False


def test_a_pairing_of_a_missing_shard_hides_no_other_pairing() -> None:
    good = pairing(shard(4), shard(5))

    result = naming(pairing(shard(4), shard(3), pairing_id="2026-12-02-engine"), good)

    assert (result.pairings, result.names_missing) == ((good,), True)


@pytest.mark.parametrize("named", [shard(4), shard(4, 6)])
def test_either_file_that_carries_one_shard_number_names_it(named: str) -> None:
    twice = ShardSet(
        name="gguf/tables-*.gguf",
        state="partial",
        source="gguf-split-count",
        required=5,
        archived=1,
        missing=(shard(1), shard(2), shard(3), shard(5)),
        held=((shard(4), shard(4, 6)),),
    )
    found = pairing(named)

    assert naming(found, shard_set=twice).pairings == (found,)


def test_model_ids_compare_ignoring_case() -> None:
    found = pairing(shard(4), home="Acme/Tables")

    assert naming(found, home="acme/TABLES").pairings == (found,)


def test_a_produced_versions_set_is_named_by_that_version_alone() -> None:
    found = pairing(shard(4), home=VERSION)

    assert naming(found, home=VERSION).pairings == (found,)
    assert naming(found, home="@acme/tables-q4/v2").pairings == ()


@pytest.mark.parametrize(
    "shard_set", [COMPLETE, UNRECOGNIZED], ids=lambda shard_set: shard_set.state
)
def test_a_set_in_any_state_can_be_named(shard_set: ShardSet) -> None:
    found = pairing(shard(4))

    assert naming(found, shard_set=shard_set).pairings == (found,)


def test_on_a_real_archive_a_companions_set_is_named_from_another_model(tmp_path: Path) -> None:
    from llm_preserver.pairings.naming import naming_of, note_of

    arch = sharded_shelf(tmp_path)
    pairing_id = pair_most(arch)
    model_dir = arch.root / "models" / TABLES_ID
    (tables,) = shard_sets_of(load_record(model_dir), model_dir)

    result = naming_of(scan_pairings(arch.root), TABLES_ID, tables)

    (found,) = result.pairings
    assert (found.model_id, found.id) == (BIG_ID, pairing_id)
    assert note_of(found) == "ngram table from tables-GGUF"


# --- Which one comes first. ---


def dated(day: int, note: str | None = None) -> IndexedPairing:
    return pairing(
        shard(4),
        pairing_id=f"2026-12-{day:02d}-engine",
        created_at=datetime(2026, 12, day, 12, tzinfo=UTC),
        note=note,
    )


@pytest.mark.parametrize(
    ("notes", "order"),
    [
        ({1: None, 2: None, 3: None}, [3, 2, 1]),
        ({1: "old", 2: "new", 3: "newest"}, [3, 2, 1]),
        ({1: "old", 2: "new", 3: None, 4: None}, [2, 4, 3, 1]),
        ({1: "old", 2: " \n\t ", 3: ""}, [1, 3, 2]),
    ],
    ids=["no-notes", "all-notes", "newest-with-a-note-first", "whitespace-is-no-note"],
)
def test_the_newest_with_a_note_comes_first_then_the_rest_newest_first(
    notes: dict[int, str | None], order: list[int]
) -> None:
    entries = [dated(day, note) for day, note in notes.items()]

    found = naming(*entries).pairings

    assert [entry.id for entry in found] == [f"2026-12-{day:02d}-engine" for day in order]


def test_newest_is_judged_in_utc() -> None:
    """01:00 at +03:00 is the later wall-clock date and the earlier moment."""
    earlier = pairing(
        shard(4), pairing_id="2026-12-02-a", created_at=datetime(2026, 12, 2, 1, tzinfo=PLUS_THREE)
    )
    later = pairing(
        shard(4), pairing_id="2026-12-01-b", created_at=datetime(2026, 12, 1, 23, tzinfo=UTC)
    )

    assert naming(later, earlier).pairings == (later, earlier)


def test_two_made_at_one_moment_are_ordered_by_id() -> None:
    first, second = (pairing(shard(4), pairing_id=f"2026-12-01-{name}") for name in "ab")

    assert naming(first, second).pairings == naming(second, first).pairings == (second, first)


# --- Whether "no pairing" is certain. ---


@pytest.mark.parametrize(
    "index",
    [unread(newer=False), unread(newer=True), None],
    ids=["unreadable", "newer", "no-index"],
)
def test_no_pairing_is_not_certain_while_one_could_not_be_read(index: PairingIndex | None) -> None:
    from llm_preserver.pairings.naming import naming_of

    result = naming_of(index, HOME, TWO_OF_FIVE)

    assert (result.pairings, result.names_missing) == ((), False)
    assert (result.all_read, result.certain_none) == (False, False)


def test_no_pairing_is_not_certain_when_one_names_the_sets_index() -> None:
    """An index set is called by its index's path, so "no pairing names it" would be false."""
    index = "hf/model.safetensors.index.json"

    result = naming(pairing(index), shard_set=replace(TWO_OF_FIVE, name=index))

    assert (result.pairings, result.all_read, result.certain_none) == ((), True, False)


def test_a_pairing_that_was_read_is_given_beside_one_that_was_not() -> None:
    from llm_preserver.pairings.naming import naming_of

    index, found = unread(newer=False), pairing(shard(4))
    index.pairings.append(found)

    result = naming_of(index, HOME, TWO_OF_FIVE)

    assert (result.pairings, result.all_read) == ((found,), False)


# --- The note. ---


@pytest.mark.parametrize(
    ("stored", "given"),
    [(None, None), ("", None), (" \n\t ", None), ("  why\nit is so ", "  why\nit is so ")],
    ids=["absent", "empty", "whitespace", "kept-as-stored"],
)
def test_a_note_is_given_as_stored_or_not_at_all(stored: str | None, given: str | None) -> None:
    from llm_preserver.pairings.naming import note_of

    assert note_of(pairing(shard(4), note=stored)) == given
