"""``pair add``, ``verify`` and ``show`` state a partly paired set (spec 0042 criteria 5-9, 13).

Which shards count is pinned in ``test_partly_paired.py`` and ``remove``'s
guard in ``test_remove_partly_paired.py``; these tests pin the line's
wording once and that each command prints it, carries it in ``--json``,
and judges as before. ``pair list`` must not gain the field: the tests in
``test_cli_show_json*.py`` compare its entries with ``show``'s.

Expected red (test-first): no command prints or carries it, and ``remove``
deletes the shard (behavior-level AssertionError or KeyError).
"""

import json
from pathlib import Path

import pytest
from coverage_shapes import gguf_set, named_files, shard_name
from json_read_shapes import read_json
from migrate_shapes import build_directory
from pairing_shapes import Shelf, model_pairings, pair, request
from partly_paired_shapes import (
    BIG_ID,
    BIG_JSON,
    BIG_LINE,
    MINE,
    TABLES_ID,
    TABLES_JSON,
    TABLES_LINE,
    admit_shards,
    big,
    most_files,
    named_lines,
    pair_most,
    run,
    sharded_shelf,
)
from produced_shapes import PRODUCED_ID, unlock, version_path
from sources_shapes import file_policy

TRIO_ID = "acme/trio-GGUF"
TRIO = "gguf/trio-Q8"


@pytest.fixture
def arch(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Shelf:
    monkeypatch.delenv("LLM_PRESERVER_ARCHIVE", raising=False)
    monkeypatch.setattr("llm_preserver.cli.sources_cmd.URL_POLICY", file_policy())
    return sharded_shelf(tmp_path)


def add(arch: Shelf, files: list[str], *extra: str, model_id: str = BIG_ID) -> str:
    """``pair add`` of ``files``; its exit code is 0 whatever the pairing leaves out."""
    argv = ["pair", "add", model_id, "--engine", arch.engine.url, "--commit", arch.engine_sha]
    for text in files:
        argv += ["--file", text]
    result, out = run(*argv, *extra, str(arch.root))
    assert result.exit_code == 0, out
    return result.stdout if "--json" in extra else out


def advisories(out: str) -> list[str]:
    return [line.strip() for line in out.splitlines() if line.strip().startswith("advisory: ")]


def note_line(out: str) -> str:
    """The one advisory that is not about a set."""
    found = [line for line in advisories(out) if line not in named_lines(out)]
    assert len(found) == 1, out
    return found[0]


# --- pair add. ---


def test_pair_add_prints_a_line_per_partly_paired_set_and_records_the_pairing(
    arch: Shelf,
) -> None:
    out = add(arch, most_files(), "--note", "ngram table from tables-GGUF")

    assert advisories(out) == [BIG_LINE, TABLES_LINE]
    assert len(model_pairings(arch.root, BIG_ID)) == 1


@pytest.mark.parametrize(
    ("payloads", "line"),
    [
        (
            gguf_set(TRIO, 3, [1, 2]),
            f"advisory: names 1 of 3 shards of {TRIO_ID}/{TRIO}-*.gguf;"
            " not named: 2 (archived), 3 (not archived)",
        ),
        (
            named_files(shard_name(TRIO, n, 3, ".gguf_file") for n in (1, 2, 3)),
            f"advisory: names 1 shard of {TRIO_ID}/{TRIO}-*.gguf_file,"
            " a set the tool cannot count; not named: 2-3 (archived)",
        ),
    ],
    ids=["archived-first-in-a-mixed-list", "a-set-it-cannot-count"],
)
def test_the_line_for_a_mixed_list_and_for_a_set_without_a_total(
    arch: Shelf, payloads: dict[str, bytes], line: str
) -> None:
    build_directory(arch.root, TRIO_ID, [("gguf", TRIO_ID, payloads)])

    out = add(arch, [f"{min(payloads)}:primary"], "--note", "why", model_id=TRIO_ID)

    assert advisories(out) == [line]


def test_a_plan_and_a_re_run_print_the_same_lines(arch: Shelf) -> None:
    planned = add(arch, most_files(), "--note", "why", "--plan")
    assert model_pairings(arch.root, BIG_ID) == []
    add(arch, most_files(), "--note", "why")

    again = add(arch, most_files(), "--note", "why")

    assert "already recorded" in again
    assert advisories(planned) == advisories(again) == [BIG_LINE, TABLES_LINE]


def test_without_a_note_pair_add_asks_for_one_while_it_can_still_be_given(arch: Shelf) -> None:
    """Once recorded, the pairing cannot be changed, so the remedy differs."""
    planned = note_line(add(arch, most_files(), "--plan"))
    recorded = note_line(add(arch, most_files()))
    planned_too_late = note_line(add(arch, most_files(), "--plan"))

    assert "--note" in planned
    assert "--note" in recorded
    assert "second pairing" in recorded
    assert "second pairing" not in planned
    assert planned_too_late == recorded


def test_an_empty_note_counts_as_no_note(arch: Shelf) -> None:
    assert "--note" in note_line(add(arch, most_files(), "--note", "", "--plan"))


def test_a_pairing_naming_every_shard_gets_no_advisory_without_a_note(arch: Shelf) -> None:
    files = [f"{big(1)}:primary", *(f"{big(n)}:other" for n in range(2, 10))]

    data = json.loads(add(arch, files, "--plan", "--json"))["data"]

    assert (data["partly_paired_sets"], data["advisories"]) == ([], [])
    assert advisories(add(arch, files, "--plan")) == []


def test_pair_add_json_carries_the_sets_and_the_printed_lines(arch: Shelf) -> None:
    data = json.loads(add(arch, most_files(), "--plan", "--json"))["data"]
    printed = advisories(add(arch, most_files(), "--plan"))

    assert data["partly_paired_sets"] == [BIG_JSON, TABLES_JSON]
    assert data["advisories"] == printed
    assert printed[:2] == [BIG_LINE, TABLES_LINE]
    assert len(printed) == 3  # and the line asking for a note


# --- verify. ---


@pytest.mark.parametrize("extra", [(), ("--quick",)], ids=["full", "quick"])
def test_verify_prints_the_lines_under_a_pairing_it_still_calls_intact(
    arch: Shelf, extra: tuple[str, ...]
) -> None:
    pairing_id = pair_most(arch)

    result, out = run("verify", str(arch.root), *extra)

    assert result.exit_code == 0, out
    lines = [line.strip() for line in out.splitlines()]
    assert "1 pairing(s): 1 intact" in lines
    at = lines.index(f"pairing {BIG_ID} {pairing_id}  intact")
    assert lines[at + 1 : at + 3] == [BIG_LINE, TABLES_LINE], out


def test_verify_json_carries_the_sets_on_the_pairing(arch: Shelf) -> None:
    pair_most(arch)

    (pairing,) = read_json("verify", str(arch.root))["data"]["pairings"]["pairings"]

    assert pairing["partly_paired_sets"] == [BIG_JSON, TABLES_JSON]
    assert pairing["integrity"] == "intact"


def test_verify_json_is_null_when_a_record_is_unreadable_and_text_says_what_it_knows(
    arch: Shelf,
) -> None:
    pair_most(arch)
    record = arch.root / "models" / TABLES_ID / "model-record.json"
    record.write_text("{not json", encoding="utf-8")

    data = read_json("verify", "--repo", BIG_ID, str(arch.root), code=5)["data"]
    _, out = run("verify", "--repo", BIG_ID, str(arch.root))

    (pairing,) = data["pairings"]["pairings"]
    assert pairing["partly_paired_sets"] is None
    assert named_lines(out) == [BIG_LINE]


# --- show. ---


@pytest.mark.parametrize(
    ("shown", "line", "fact"),
    [(BIG_ID, BIG_LINE, BIG_JSON), (TABLES_ID, TABLES_LINE, TABLES_JSON)],
    ids=["the-pairings-own-model", "a-companion"],
)
def test_show_states_only_the_shown_models_set_under_the_pairing(
    arch: Shelf, shown: str, line: str, fact: dict[str, object]
) -> None:
    pairing_id = pair_most(arch)

    _, out = run("show", shown, str(arch.root))
    (pairing,) = read_json("show", shown, str(arch.root))["data"]["pairings"]

    assert named_lines(out) == [line]
    assert out.index(f"{BIG_ID}/{pairing_id}") < out.index(line)
    assert pairing["partly_paired_sets"] == [fact]


def test_show_states_a_produced_versions_set(arch: Shelf, tmp_path: Path) -> None:
    admit_shards(arch, tmp_path)
    first = f"v1/{shard_name(MINE, 1, 3)}:primary"
    pair(arch.root, request(arch, model_id=PRODUCED_ID, files=[first]))

    _, out = run("show", PRODUCED_ID, str(arch.root))
    (version,) = read_json("show", PRODUCED_ID, str(arch.root))["data"]["versions"]

    assert named_lines(out) == [
        f"advisory: names 1 of 3 shards of {PRODUCED_ID}/v1/{MINE}-*.gguf;"
        " not named: 2-3 (archived)"
    ]
    (pairing,) = version["pairings"]
    assert pairing["partly_paired_sets"] == [
        {
            "model_id": f"{PRODUCED_ID}/v1",
            "name": f"{MINE}-*.gguf",
            "required": 3,
            "named": 1,
            "not_named": [{"path": shard_name(MINE, n, 3), "archived": True} for n in (2, 3)],
        }
    ]


def test_show_json_is_null_for_a_version_whose_record_is_unreadable(
    arch: Shelf, tmp_path: Path
) -> None:
    admit_shards(arch, tmp_path)
    first = f"v1/{shard_name(MINE, 1, 3)}:primary"
    pair(arch.root, request(arch, model_id=PRODUCED_ID, files=[first]))
    record = version_path(arch.root) / "model-record.json"
    unlock(record)
    record.write_text("{not json", encoding="utf-8")

    (version,) = read_json("show", PRODUCED_ID, str(arch.root))["data"]["versions"]

    (pairing,) = version["pairings"]
    assert pairing["partly_paired_sets"] is None


# --- The issue's reproduction (criterion 13). ---


def test_a_shard_left_out_is_said_then_guarded_then_said_to_be_gone(arch: Shelf) -> None:
    trio = gguf_set(TRIO, 3, [1, 2, 3])
    model_dir = build_directory(arch.root, TRIO_ID, [("gguf", TRIO_ID, trio)])
    third = model_dir / shard_name(TRIO, 3, 3)
    partly = f"advisory: names 1 of 3 shards of {TRIO_ID}/{TRIO}-*.gguf; not named: "
    remove = ("remove", TRIO_ID, str(arch.root), "--include", "*00003-of*", "--yes")

    added = add(arch, [f"{shard_name(TRIO, 1, 3)}:primary"], model_id=TRIO_ID)
    assert named_lines(added) == [f"{partly}2-3 (archived)"]

    refused, out = run(*remove)
    assert refused.exit_code == 2, out
    assert third.is_file()

    allowed, out = run(*remove, "--allow-partly-paired")
    assert allowed.exit_code == 0, out
    assert not third.exists()

    verified, out = run("verify", "--repo", TRIO_ID, str(arch.root))
    assert verified.exit_code == 0, out
    (directory,) = model_pairings(arch.root, TRIO_ID)
    assert f"pairing {TRIO_ID} {directory.name}  intact" in out.splitlines()
    assert named_lines(out) == [f"{partly}2 (archived), 3 (not archived)"]
