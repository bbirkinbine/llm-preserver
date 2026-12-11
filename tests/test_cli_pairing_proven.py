"""Where a pairing's derived test state shows (spec 0035 criterion 12).

The state rule itself is pinned in ``test_pairings_result_history.py``;
these tests check only how each command renders it:

* ``status``'s pairing cell: ``<id> proven`` or ``<id> recorded``, then
  ``, last test failed <date>`` when the latest result is not a pass
  (a timeout included), then the existing ``, closure incomplete``.
* ``show MODEL_ID``: the pairing's head line carries the state word,
  and a line reads ``last test: <outcome> <date> (<n> results)`` or
  ``last test: none``, with ``, <n> unreadable`` added when some result
  files could not be read; ``<n> results`` counts readable ones.
* ``show URL``: the state word only, no test line.
* ``pair list``: ``state`` is ``proven`` or ``recorded``; each ``--json``
  entry gains ``tests: {count, latest: {file, started_at, outcome} |
  null, unreadable: [...]}``, null for an unreadable or newer pairing;
  the text output names the latest result's outcome and date.

``<date>`` is the latest result's UTC ``started_at`` date,
``YYYY-MM-DD``, as ``status`` prints other dates. ``verify`` ignoring
``tests/`` is already pinned by
``test_cli_verify_pairings.py::test_an_intact_pairing_with_a_tests_subdirectory_exits_zero``.

Output is ``click.unstyle``d before substring asserts; lines are read
from ``result.output`` alone.

Expected red (test-first): every pairing reads ``recorded`` and no test
line or ``tests`` key exists yet (behavior-level AssertionError).
"""

import json
from datetime import UTC, datetime
from pathlib import Path

import click
import pytest
from loadtest_shapes import PairShelf, pair_shelf, plant_outcome, plant_result
from pairing_shapes import MODEL_ID, pair, partial_engine, read_pairing, request, write_pairing
from sources_shapes import file_policy
from typer.testing import CliRunner, Result

from llm_preserver.cli import app

runner = CliRunner()

PASSED = "2026-11-30T12:00:00Z"
FAILED = "2026-12-01T12:00:00Z"
FAILED_DATE = "2026-12-01"


@pytest.fixture(autouse=True)
def _cli_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LLM_PRESERVER_ARCHIVE", raising=False)
    monkeypatch.setattr("llm_preserver.cli.sources_cmd.URL_POLICY", file_policy())


@pytest.fixture
def arch(tmp_path: Path) -> PairShelf:
    return pair_shelf(tmp_path)


def run(*argv: str) -> tuple[Result, str]:
    result = runner.invoke(app, list(argv))
    out = click.unstyle(result.output)
    assert result.exit_code == 0, out
    return result, out


def status_cell(root: Path, model_id: str = MODEL_ID) -> str:
    """The model's ``status`` row, from its pairing id onwards."""
    _, out = run("status", str(root))
    (line,) = [line for line in out.splitlines() if line.split()[:1] == [model_id]]
    return line


def proven_then_failed(pairing_dir: Path) -> str:
    """A pass, then a later fail; returns the fail's file name."""
    plant_outcome(pairing_dir, "pass", PASSED)
    return plant_outcome(pairing_dir, "fail", FAILED)


# --- status (criterion 12, first item). ---


@pytest.mark.parametrize(
    ("outcomes", "cell"),
    [
        ([("pass", PASSED)], "{id} proven"),
        ([("pass", PASSED), ("fail", FAILED)], "{id} proven, last test failed 2026-12-01"),
        ([("timeout", FAILED)], "{id} recorded, last test failed 2026-12-01"),
    ],
    ids=["passed", "proven-then-failed", "timed-out"],
)
def test_status_pairing_cell_shows_proven_or_recorded_and_a_failed_latest_test(
    arch: PairShelf, outcomes: list[tuple[str, str]], cell: str
) -> None:
    for outcome, at in outcomes:
        plant_outcome(arch.pairing_dir, outcome, at)

    line = status_cell(arch.root)

    expected = cell.format(id=arch.pairing_dir.name)
    assert line.rstrip().endswith(expected), line
    if "last test" not in expected:
        assert "last test" not in line, line


def test_status_cell_puts_closure_incomplete_after_the_failed_test(
    arch: PairShelf, tmp_path: Path
) -> None:
    older = {**read_pairing(arch.pairing_dir), "created_at": "2020-01-01T00:00:00Z"}
    write_pairing(arch.pairing_dir, older)  # so the partial pairing is the latest
    url, sha = partial_engine(tmp_path, arch.root)
    partial = pair(arch.root, request(arch.shelf, engine=url, commit=sha))
    partial_dir = arch.root / "pairings" / MODEL_ID / partial.id  # type: ignore[attr-defined]
    plant_outcome(partial_dir, "fail", FAILED)

    line = status_cell(arch.root)

    expected = f"{partial_dir.name} recorded, last test failed {FAILED_DATE}, closure incomplete"
    assert line.rstrip().endswith(expected), line


def _older_copy(pairing_dir: Path, name: str, created_at: str) -> Path:
    """A copy of the pairing at ``pairing_dir`` named ``name``, created at ``created_at``."""
    content = {**read_pairing(pairing_dir), "id": name, "created_at": created_at}
    write_pairing(pairing_dir.parent / name, content)
    return pairing_dir.parent / name


@pytest.mark.parametrize("newest_outcome", [None, "fail", "pass"])
def test_status_cell_names_the_newest_older_proven_pairing_last(
    arch: PairShelf, tmp_path: Path, newest_outcome: str | None
) -> None:
    """A correction recorded as a new pairing does not hide the model's proven route."""
    oldest = _older_copy(arch.pairing_dir, "oldest-proven", "2019-01-01T00:00:00Z")
    older = {**read_pairing(arch.pairing_dir), "created_at": "2020-01-01T00:00:00Z"}
    write_pairing(arch.pairing_dir, older)
    for proven in (oldest, arch.pairing_dir):
        plant_outcome(proven, "pass", PASSED)
    url, sha = partial_engine(tmp_path, arch.root)
    newest = pair(arch.root, request(arch.shelf, engine=url, commit=sha))
    newest_dir = arch.root / "pairings" / MODEL_ID / newest.id  # type: ignore[attr-defined]
    if newest_outcome is not None:
        plant_outcome(newest_dir, newest_outcome, FAILED)

    line = status_cell(arch.root).rstrip()

    head = {
        None: f"{newest_dir.name} recorded, closure incomplete",
        "fail": f"{newest_dir.name} recorded, last test failed {FAILED_DATE}, closure incomplete",
        "pass": f"{newest_dir.name} proven, closure incomplete",
    }[newest_outcome]
    tail = "" if newest_outcome == "pass" else f", {arch.pairing_dir.name} proven"
    assert line.endswith(head + tail), line
    assert "oldest-proven" not in line, line


# --- show MODEL_ID (criterion 12, second item). ---


@pytest.mark.parametrize(
    ("plant", "state", "test_line"),
    [
        ("nothing", "recorded", "last test: none"),
        ("junk-only", "recorded", "last test: none, 1 unreadable"),
        ("proven-then-failed", "proven", "last test: fail 2026-12-01 (2 results), 1 unreadable"),
    ],
    ids=["no-results", "junk-only", "proven-then-failed"],
)
def test_show_model_gives_each_pairing_its_state_and_latest_test(
    arch: PairShelf, plant: str, state: str, test_line: str
) -> None:
    if plant != "nothing":
        plant_result(arch.pairing_dir, "{not json", name="20261202T120000Z.json")
    if plant == "proven-then-failed":
        proven_then_failed(arch.pairing_dir)

    _, out = run("show", MODEL_ID, str(arch.root))

    lines = out.splitlines()
    (at,) = [i for i, line in enumerate(lines) if arch.qualified_id in line]
    assert lines[at].split()[-1] == state, out
    block = []
    for line in lines[at + 1 :]:
        if not line.startswith("  "):
            break
        block.append(line.strip())
    assert test_line in block, out


# --- show URL (criterion 12, third item). ---


def test_show_url_gives_the_state_word_only(arch: PairShelf) -> None:
    proven_then_failed(arch.pairing_dir)

    _, out = run("show", arch.shelf.engine.url, str(arch.root))

    (line,) = [line for line in out.splitlines() if arch.qualified_id in line]
    assert line.split()[-1] == "proven", out
    assert "last test" not in out, out


# --- pair list (criterion 12, fourth item). ---


def test_pair_list_json_gives_state_and_tests_with_readable_count_latest_and_unreadable(
    arch: PairShelf,
) -> None:
    failed = proven_then_failed(arch.pairing_dir)
    junk = plant_result(arch.pairing_dir, "{not json", name="20261202T120000Z.json")

    result, _ = run("pair", "list", MODEL_ID, str(arch.root), "--json")

    (entry,) = json.loads(result.stdout)["data"]["pairings"]
    assert entry["state"] == "proven"
    tests = entry.get("tests") or {}
    assert (tests.get("count"), tests.get("unreadable")) == (2, [junk])
    latest = tests.get("latest") or {}
    assert (latest.get("file"), latest.get("outcome")) == (failed, "fail")
    assert datetime.fromisoformat(latest["started_at"]) == datetime(2026, 12, 1, 12, tzinfo=UTC)


def test_pair_list_json_tests_are_empty_when_untested_and_null_when_unreadable(
    arch: PairShelf,
) -> None:
    home = arch.root / "pairings" / MODEL_ID
    broken = home / "2026-01-05-llama.cpp"
    broken.mkdir()
    (broken / "pairing.json").write_text("{not json", encoding="utf-8")
    newer = home / "2026-01-06-llama.cpp"
    write_pairing(newer, {**read_pairing(arch.pairing_dir), "schema_version": 2, "id": newer.name})

    result, _ = run("pair", "list", MODEL_ID, str(arch.root), "--json")

    entries = {e["id"]: e for e in json.loads(result.stdout)["data"]["pairings"]}
    untested = entries[arch.pairing_dir.name]
    assert untested["state"] == "recorded"
    assert untested.get("tests") == {"count": 0, "latest": None, "unreadable": []}
    for skipped, state in ((broken, "unreadable"), (newer, "newer")):
        entry = entries[skipped.name]
        assert (entry["state"], entry.get("tests", "absent")) == (state, None), entry


def test_pair_list_text_shows_proven_and_the_latest_tests_outcome_and_date(
    arch: PairShelf,
) -> None:
    proven_then_failed(arch.pairing_dir)

    _, out = run("pair", "list", MODEL_ID, str(arch.root))

    lines = out.splitlines()
    (at,) = [i for i, line in enumerate(lines) if line.split()[1:2] == [arch.pairing_dir.name]]
    assert lines[at].split()[2] == "proven", out
    block = []
    for line in lines[at + 1 :]:
        if not line.startswith("  "):
            break
        block.append(line)
    naming = [line for line in block if FAILED_DATE in line and "fail" in line]
    assert len(naming) == 1, out
