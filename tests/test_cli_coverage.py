"""``status``, ``show`` and ``verify`` print shard coverage (spec 0041 criteria 7-10).

The derivation itself is pinned in ``test_coverage_gguf.py``,
``test_coverage_index.py`` and ``test_coverage_names.py``; these tests pin
what each command prints for it, once for a hub model and once for a
produced version, and that a gap changes no state, total or exit code.

``test_cli_reads_golden.py`` holds no shard-shaped names, so it pins that
a model without shard sets prints today's text.

Output is ``click.unstyle``d; lines are counted on ``result.output`` alone.

Expected red (test-first): no command prints coverage yet
(behavior-level AssertionError).
"""

import json
import re
from pathlib import Path

import click
import pytest
from coverage_shapes import (
    MODEL_ID,
    gguf_set,
    gguf_shard,
    index_file,
    lay_model,
    named_files,
    only_set,
    shard_name,
)
from migrate_shapes import build_directory
from pairing_shapes import Shelf
from produced_shapes import PRODUCED_ID, admit, admit_request, make_output, produced_shelf
from typer.testing import CliRunner

from llm_preserver.cli import app

Q8 = "gguf/tiny-Q8_0"
EIGHT_OF_NINE = gguf_set(Q8, 9, [1, 2, 3, 4, 5, 6, 7, 9])
ONE_OF_TWO_BY_NAME = named_files(["gguf/model-00001-of-00002.safetensors"])
UNRECOGNIZED = named_files(["gguf/tiny-Q4_K-00001-of-00008.gguf_file"])
COMPLETE = gguf_set("gguf/tiny-Q6_K", 2, [1, 2])
UNBELIEVABLE = named_files(["gguf/huge-00001-of-99999.safetensors"])
WRONG_FORMAT = "not counted: .gguf_file is not a shard format this tool reads"
INDEX = "hf-snapshot/model.safetensors.index.json"


def run(model_dir: Path, command: str, *argv: str, code: int = 0) -> list[str]:
    """The command's output lines for the archive holding ``model_dir``."""
    result = CliRunner().invoke(app, [command, *argv, str(model_dir.parents[2])])
    out = click.unstyle(result.output)
    assert result.exit_code == code, out
    return out.splitlines()


def completeness(lines: list[str], label: str = MODEL_ID) -> str:
    """The completeness cell of the status row for ``label``."""
    (row,) = [re.split(r"\s{2,}", line) for line in lines if line.startswith(f"{label}  ")]
    return row[4]


def block(lines: list[str]) -> list[str]:
    """The lines of ``show``'s ``Shard sets:`` block, up to the next blank line."""
    starts = [i for i, line in enumerate(lines) if line.strip().casefold() == "shard sets:"]
    assert len(starts) == 1, "\n".join(lines)
    rest = [*lines[starts[0] + 1 :], ""]
    return rest[: next(i for i, line in enumerate(rest) if not line.strip())]


def only_line(lines: list[str], text: str) -> str:
    """The single line containing ``text``."""
    found = [line for line in lines if text in line]
    assert len(found) == 1, "\n".join(lines)
    return found[0]


def advisories(lines: list[str]) -> list[str]:
    return [line for line in lines if line.startswith("  advisory: ")]


@pytest.mark.parametrize(
    ("payloads", "cell"),
    [
        (COMPLETE, "ok"),
        (EIGHT_OF_NINE | COMPLETE, "ok · 8/9"),
        (ONE_OF_TWO_BY_NAME, "ok · 1/2 filename-derived"),
        (UNRECOGNIZED, "ok · 1 uncounted shard set"),
        (UNRECOGNIZED | UNBELIEVABLE, "ok · 2 uncounted shard sets"),
        (COMPLETE | UNRECOGNIZED, "ok · 1 complete, 1 uncounted shard sets"),
        (EIGHT_OF_NINE | UNRECOGNIZED, "ok · 1 partial, 1 uncounted shard sets"),
        (
            COMPLETE | EIGHT_OF_NINE | UNRECOGNIZED,
            "ok · 1 complete, 1 partial, 1 uncounted shard sets",
        ),
        (EIGHT_OF_NINE | ONE_OF_TWO_BY_NAME, "ok · 2 partial shard sets"),
    ],
    ids=[
        "complete",
        "partial",
        "by-name",
        "uncounted",
        "two-uncounted",
        "complete-and-uncounted",
        "partial-and-uncounted",
        "one-of-each",
        "two-partial",
    ],
)
def test_status_says_what_the_shard_sets_lack(
    tmp_path: Path, payloads: dict[str, bytes], cell: str
) -> None:
    assert completeness(run(lay_model(tmp_path, payloads), "status")) == cell


def test_status_adds_coverage_to_a_cell_that_is_not_ok(tmp_path: Path) -> None:
    model_dir = lay_model(tmp_path, EIGHT_OF_NINE)
    record_path = model_dir / "model-record.json"
    record = json.loads(record_path.read_text(encoding="utf-8"))
    record_path.write_text(json.dumps(record | {"license": None}), encoding="utf-8")

    assert completeness(run(model_dir, "status")) == "no license · 8/9"


@pytest.mark.parametrize(
    ("payloads", "name", "count", "source", "missing"),
    [
        (EIGHT_OF_NINE, f"{Q8}-*.gguf", "8/9", "split.count", "missing 8"),
        (gguf_set(Q8, 5, [4, 5]), f"{Q8}-*.gguf", "2/5", "split.count", "missing 1-3"),
        (gguf_set(Q8, 5, [3, 4]), f"{Q8}-*.gguf", "2/5", "split.count", r"missing 1-2\D+5"),
        (ONE_OF_TWO_BY_NAME, "gguf/model-*.safetensors", "1/2", "filename-derived", "missing 2"),
        (
            {
                INDEX: index_file(["text.safetensors", "vision.safetensors"]),
                **named_files(["hf-snapshot/text.safetensors"]),
            },
            INDEX,
            "1/2",
            "safetensors index",
            r"missing \S*vision\.safetensors",
        ),
    ],
    ids=["one-gap", "a-range", "a-range-and-one", "by-name", "index-without-shard-numbers"],
)
def test_show_lists_a_partial_set_with_its_count_source_and_gap(
    tmp_path: Path, payloads: dict[str, bytes], name: str, count: str, source: str, missing: str
) -> None:
    line = only_line(block(run(lay_model(tmp_path, payloads), "show", MODEL_ID)), name)

    assert re.search(rf"(?<!\d){count}(?!\d)", line)
    assert source in line
    assert re.search(rf"{missing}(?![\d-])", line)


def test_show_lists_complete_and_unrecognized_sets_after_the_record(tmp_path: Path) -> None:
    lines = run(lay_model(tmp_path, COMPLETE | UNRECOGNIZED), "show", MODEL_ID)

    complete = only_line(block(lines), "gguf/tiny-Q6_K-*.gguf")
    assert "2/2" in complete
    assert "split.count" in complete
    assert "missing" not in complete
    assert only_line(block(lines), "gguf/tiny-Q4_K-*.gguf_file").endswith(WRONG_FORMAT)
    last_record_row = max(i for i, line in enumerate(lines) if line.startswith("| "))
    assert lines.index("Shard sets:") > last_record_row


@pytest.mark.parametrize("argv", [("show", MODEL_ID), ("verify",)], ids=["show", "verify"])
def test_an_unbelievable_total_is_the_reason_given_not_the_format(
    tmp_path: Path, argv: tuple[str, ...]
) -> None:
    lines = run(lay_model(tmp_path, UNBELIEVABLE), *argv)

    line = only_line(lines, "gguf/huge-*.safetensors: ")
    assert line.endswith("not counted: a total of over 65536 is not believable")


def test_show_says_why_metadata_was_not_used(tmp_path: Path) -> None:
    model_dir = lay_model(tmp_path, {shard_name(Q8, 2, 3): b"not a gguf header"})

    assert only_set(model_dir).note in "\n".join(block(run(model_dir, "show", MODEL_ID)))


def test_a_missing_name_from_an_index_cannot_forge_an_output_line(tmp_path: Path) -> None:
    """Index names are hub text that no record validator has checked."""
    held = "model-00001-of-00002.safetensors"
    index = index_file([held, "x\nforged  valid.safetensors"])
    model_dir = lay_model(tmp_path, {INDEX: index, **named_files([f"hf-snapshot/{held}"])})

    shown = block(run(model_dir, "show", MODEL_ID))
    verified = run(model_dir, "verify")

    assert len(advisories(verified)) == 1
    assert not [line for line in [*shown, *verified] if line.startswith("forged")]


@pytest.mark.parametrize(
    ("argv", "damaged", "state", "code"),
    [((), False, "valid", 0), (("--quick",), False, "complete", 0), ((), True, "invalid", 5)],
    ids=["full", "quick", "drift"],
)
def test_verify_advises_per_lacking_set_and_judges_as_before(
    tmp_path: Path, argv: tuple[str, ...], damaged: bool, state: str, code: int
) -> None:
    model_dir = lay_model(tmp_path, EIGHT_OF_NINE | UNRECOGNIZED | COMPLETE)
    if damaged:
        shard = model_dir / shard_name("gguf/tiny-Q6_K", 2, 2)
        shard.write_bytes(shard.read_bytes()[:-1] + b"!")

    lines = run(model_dir, "verify", *argv, code=code)

    found = advisories(lines)
    assert len(found) == 2, "\n".join(lines)
    partial = only_line(found, f"{Q8}-*.gguf")
    assert all(text in partial for text in ("8/9", "split.count", "missing 8"))
    assert only_line(found, "gguf/tiny-Q4_K-*.gguf_file").endswith(WRONG_FORMAT)
    verdict, total = lines.index(f"{MODEL_ID}  {state}"), lines.index(f"1 model: 1 {state}")
    assert all(verdict < lines.index(line) < total for line in found)


@pytest.fixture
def version_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A produced version whose one output is shard 2 of 3."""
    monkeypatch.delenv("LLM_PRESERVER_ARCHIVE", raising=False)
    arch: Shelf = produced_shelf(tmp_path)
    local = make_output(tmp_path, content=gguf_shard(2, 3))
    outputs = [f"{local}:{shard_name('gguf/mine', 2, 3)}"]
    admit(arch.root, admit_request(arch, local, outputs=outputs))
    return arch.root / "models" / PRODUCED_ID


def test_status_reports_coverage_on_a_produced_version_row(version_dir: Path) -> None:
    assert completeness(run(version_dir, "status"), f"{PRODUCED_ID} v1") == "ok · 1/3"


def test_show_lists_the_shard_sets_of_a_produced_version(version_dir: Path) -> None:
    line = only_line(block(run(version_dir, "show", PRODUCED_ID)), "gguf/mine-*.gguf")

    assert re.search(r"(?<!\d)1/3(?!\d)", line)
    assert "split.count" in line


@pytest.mark.parametrize("argv", [(), ("--quick",)], ids=["full", "quick"])
def test_verify_advises_on_a_produced_version_and_calls_it_intact(
    version_dir: Path, argv: tuple[str, ...]
) -> None:
    lines = run(version_dir, "verify", "--repo", PRODUCED_ID, *argv)

    (advisory,) = advisories(lines) or [""]
    assert all(text in advisory for text in ("gguf/mine-*.gguf", "1/3", "split.count"))
    assert lines.index(advisory) > lines.index(f"{PRODUCED_ID} v1  intact")
    assert "1 produced version(s): 1 intact" in lines


@pytest.mark.parametrize(
    "payloads",
    [
        {shard_name(Q8, n, 9): gguf_shard(n, 2) for n in (1, 2)},
        named_files(
            f"hf-snapshot/model-{part}.safetensors"
            for part in ("00001-of-00002", "00002-of-00002", "00003-of-00003")
        ),
        {shard_name(Q8, n, 2): gguf_shard(n, 2) for n in (1, 2, 5)},
    ],
    ids=["header-against-names", "names-against-names", "number-past-the-total"],
)
def test_verify_mentions_a_complete_set_whose_names_disagree(
    tmp_path: Path, payloads: dict[str, bytes]
) -> None:
    model_dir = lay_model(tmp_path, payloads)

    assert only_set(model_dir).state == "complete"
    assert len(advisories(run(model_dir, "verify"))) == 1
    assert completeness(run(model_dir, "status")) == "ok"


def test_a_hostile_index_name_does_not_stop_the_audit(tmp_path: Path) -> None:
    """An unencodable name once ended ``verify`` before the next model."""
    held = "model-00001-of-00002.safetensors"
    files = {INDEX: index_file([held, "x\ud800"]), **named_files([f"hf-snapshot/{held}"])}
    model_dir = lay_model(tmp_path, files)
    later = build_directory(
        model_dir.parents[2], "zzz/later", [("gguf", "zzz/later", {"gguf/w.gguf": b"weights"})]
    )
    (later / "gguf/w.gguf").write_bytes(b"damaged")

    assert "zzz/later  invalid" in run(model_dir, "verify", code=5)
    run(model_dir, "show", MODEL_ID)
