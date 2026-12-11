"""A pairing's derived test state (spec 0035 criterion 11).

State is never stored: it is read from the pairing's ``tests/`` on
every read. A pairing with any readable ``pass`` result is ``proven``;
otherwise ``recorded``. The latest result is the one with the newest
``started_at`` (compared as instants), a tie broken by file name, the
greater name winning. A later failure does not undo ``proven`` and is
still the latest. A result file that cannot be read, or that needs a
newer reader than this tool, counts toward nothing and is listed by
name, never treated as a failure; a newer file within its
``min_reader_version`` counts. Dot entries (the store's ``.tmp-*``
temporary file, editor or OS litter) are neither counted nor listed.

Planned API (spec 0035 pass 3, module
``llm_preserver.pairings.result_history``): ``read_history(pairing_dir)
-> ResultHistory`` with ``count`` (readable results), ``latest`` (None,
or an entry with ``file``, the result's file name, and ``result``, its
``PairTestResult``), ``unreadable`` (file names, any sequence),
``proven`` (bool). ``scan_pairings(root, *, closure, tests=False)``
fills ``IndexedPairing.tests`` only when ``tests`` is set; otherwise it
is the empty history.

Result files are planted by hand (``loadtest_shapes.plant_result``),
never by running a script.

Expected red (test-first): ``ModuleNotFoundError`` on the planned
``llm_preserver.pairings.result_history``.
"""

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
from loadtest_shapes import (
    PairShelf,
    pair_shelf,
    plant_outcome,
    plant_result,
    result_content,
)

from llm_preserver.pairings.index import scan_pairings
from llm_preserver.pairings.result_history import read_history


@pytest.fixture
def arch(tmp_path: Path) -> PairShelf:
    return pair_shelf(tmp_path)


def assert_empty(history: object) -> None:
    """The history of a pairing with no result this tool could see."""
    assert history.count == 0  # type: ignore[attr-defined]
    assert history.latest is None  # type: ignore[attr-defined]
    assert list(history.unreadable) == []  # type: ignore[attr-defined]
    assert history.proven is False  # type: ignore[attr-defined]


def test_a_pairing_with_no_tests_directory_has_an_empty_history(arch: PairShelf) -> None:
    assert not (arch.pairing_dir / "tests").exists()

    assert_empty(read_history(arch.pairing_dir))
    assert not (arch.pairing_dir / "tests").exists()  # reading never creates it


def test_one_readable_pass_makes_the_pairing_proven(arch: PairShelf) -> None:
    name = plant_outcome(arch.pairing_dir, "pass", "2026-12-01T12:00:00Z")

    history = read_history(arch.pairing_dir)

    assert (history.count, history.proven) == (1, True)
    assert history.latest is not None
    assert (history.latest.file, history.latest.result.outcome) == (name, "pass")
    assert list(history.unreadable) == []


@pytest.mark.parametrize(
    "outcomes",
    [["fail"], ["timeout"], ["fail", "timeout", "fail"]],
    ids=["fail", "timeout", "several"],
)
def test_results_without_a_pass_leave_the_pairing_recorded(
    arch: PairShelf, outcomes: list[str]
) -> None:
    for hour, outcome in enumerate(outcomes, start=10):
        plant_outcome(arch.pairing_dir, outcome, f"2026-12-01T{hour}:00:00Z")

    history = read_history(arch.pairing_dir)

    assert (history.count, history.proven) == (len(outcomes), False)
    assert history.latest is not None
    assert history.latest.result.outcome == outcomes[-1]


def test_a_later_failure_keeps_proven_and_is_the_latest(arch: PairShelf) -> None:
    plant_outcome(arch.pairing_dir, "pass", "2026-11-30T12:00:00Z")
    failed = plant_outcome(arch.pairing_dir, "fail", "2026-12-01T12:00:00Z")

    history = read_history(arch.pairing_dir)

    assert (history.count, history.proven) == (2, True)
    assert history.latest is not None
    assert (history.latest.file, history.latest.result.outcome) == (failed, "fail")


def test_the_latest_is_the_newest_started_at_as_an_instant_not_the_file_name(
    arch: PairShelf,
) -> None:
    # The greatest name holds the oldest run; the +02:00 run is 11:00 UTC,
    # an hour before the run that is the latest.
    plant_result(
        arch.pairing_dir,
        result_content(arch.pairing_dir, outcome="fail", started_at="2026-12-01T09:00:00Z"),
        name="20261201T230000Z.json",
    )
    plant_outcome(arch.pairing_dir, "timeout", "2026-12-01T13:00:00+02:00")
    newest = plant_result(
        arch.pairing_dir,
        result_content(arch.pairing_dir, outcome="pass", started_at="2026-12-01T12:00:00Z"),
        name="20261201T080000Z.json",
    )

    history = read_history(arch.pairing_dir)

    assert history.latest is not None
    assert history.latest.file == newest
    assert history.latest.result.started_at == datetime(2026, 12, 1, 12, tzinfo=UTC)


def test_a_started_at_tie_is_broken_by_the_greater_file_name(arch: PairShelf) -> None:
    at = "2026-12-01T10:00:00Z"
    later = plant_result(
        arch.pairing_dir,
        result_content(arch.pairing_dir, outcome="fail", started_at=at),
        name="20261201T100000Z-3.json",
    )
    plant_result(
        arch.pairing_dir,
        result_content(arch.pairing_dir, outcome="pass", started_at=at),
        name="20261201T100000Z-2.json",
    )

    history = read_history(arch.pairing_dir)

    assert history.latest is not None
    assert (history.latest.file, history.latest.result.outcome) == (later, "fail")


def beyond_reach(pairing_dir: Path, outcome: str, started_at: str) -> dict:
    """A result a newer tool wrote that this tool may not read (min_reader 2)."""
    content = result_content(pairing_dir, outcome=outcome, started_at=started_at)
    return {**content, "schema_version": 2, "min_reader_version": 2}


def test_unreadable_and_newer_results_count_toward_nothing_and_are_listed(
    arch: PairShelf,
) -> None:
    failed = plant_outcome(arch.pairing_dir, "fail", "2026-12-01T10:00:00Z")
    junk = plant_result(arch.pairing_dir, "{not json", name="20261201T120000Z.json")
    newer = plant_result(
        arch.pairing_dir, beyond_reach(arch.pairing_dir, "pass", "2026-12-01T13:00:00Z")
    )
    claimed = plant_result(arch.pairing_dir, "", name="20261201T140000Z.json")  # crashed write

    history = read_history(arch.pairing_dir)

    assert (history.count, history.proven) == (1, False)  # the newer pass proves nothing
    assert history.latest is not None
    assert history.latest.file == failed  # no unreadable file is the latest
    assert sorted(history.unreadable) == sorted([junk, newer, claimed])


def test_a_pairing_whose_only_results_are_unreadable_has_no_latest(arch: PairShelf) -> None:
    junk = plant_result(arch.pairing_dir, "[]", name="20261201T120000Z.json")

    history = read_history(arch.pairing_dir)

    assert (history.count, history.latest, history.proven) == (0, None, False)
    assert list(history.unreadable) == [junk]


def test_a_newer_result_within_its_min_reader_version_counts(arch: PairShelf) -> None:
    content = result_content(arch.pairing_dir, outcome="pass", started_at="2026-12-01T12:00:00Z")
    name = plant_result(
        arch.pairing_dir,
        {**content, "schema_version": 2, "min_reader_version": 1, "future_field": {"x": 1}},
    )

    history = read_history(arch.pairing_dir)

    assert (history.count, history.proven) == (1, True)
    assert history.latest is not None
    assert history.latest.file == name
    assert list(history.unreadable) == []


def test_dot_entries_and_the_stores_temp_file_are_neither_counted_nor_listed(
    arch: PairShelf,
) -> None:
    passing = result_content(arch.pairing_dir, outcome="pass", started_at="2026-12-01T12:00:00Z")
    plant_result(arch.pairing_dir, passing, name=".tmp-4242")
    plant_result(arch.pairing_dir, json.dumps(passing), name=".20261201T120000Z.json")
    plant_result(arch.pairing_dir, "\x00\x01junk", name=".DS_Store")

    assert_empty(read_history(arch.pairing_dir))


@pytest.mark.parametrize("tests", [True, False], ids=["tests-read", "cheap-scan"])
def test_scan_pairings_reads_test_results_only_when_asked(arch: PairShelf, tests: bool) -> None:
    plant_outcome(arch.pairing_dir, "pass", "2026-12-01T12:00:00Z")

    (entry,) = scan_pairings(arch.root, closure=False, tests=tests).pairings

    if tests:
        assert (entry.tests.count, entry.tests.proven) == (1, True)
    else:
        assert_empty(entry.tests)  # remove and verify keep the cheap scan
