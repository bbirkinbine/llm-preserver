"""``status`` marks a partial shard set a pairing names (spec 0043 criterion 7).

Which pairings name a set is pinned in ``test_shard_naming.py``; the cells
of a set no pairing names are in ``test_cli_coverage.py``.

Expected red (test-first): the cell has no mark (behavior-level
AssertionError). The ``unrecognized`` case pins today's behavior.
"""

import re
from pathlib import Path

import pytest
from coverage_shapes import gguf_set, named_files, shard_name
from migrate_shapes import build_directory
from pairing_shapes import Shelf, pair, request
from partly_paired_shapes import (
    TABLES_ID,
    admit_part,
    pair_most,
    pair_part,
    run,
    sharded_shelf,
    with_roles,
)
from produced_shapes import PRODUCED_ID


@pytest.fixture
def arch(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Shelf:
    """A hub model with 2 of 5 shards and a produced version with 1 of 3, neither paired."""
    monkeypatch.delenv("LLM_PRESERVER_ARCHIVE", raising=False)
    shelf = sharded_shelf(tmp_path)
    admit_part(shelf, tmp_path)
    return shelf


def cell(arch: Shelf, label: str) -> str:
    """The completeness cell of ``status``'s row for ``label``."""
    _, out = run("status", str(arch.root))
    (row,) = [line for line in out.splitlines() if line.startswith(f"{label}  ")]
    return re.split(r"\s{2,}", row)[4]


def test_status_marks_a_named_set_on_a_hub_and_a_produced_row(arch: Shelf) -> None:
    pair_most(arch)
    pair_part(arch)

    assert cell(arch, TABLES_ID) == "ok · 2/5 (paired)"
    assert cell(arch, f"{PRODUCED_ID} v1") == "ok · 1/3 (paired)"


MIXED_ID = "acme/mixed-GGUF"
PARTIAL = gguf_set("gguf/part", 3, [1])
UNCOUNTED = named_files([shard_name("gguf/odd", 1, 8, ".gguf_file")])
BY_NAME = named_files(["gguf/model-00001-of-00002.safetensors"])


@pytest.mark.parametrize(
    ("payloads", "named", "expected"),
    [
        (BY_NAME, BY_NAME, "ok · 1/2 filename-derived (paired)"),
        (PARTIAL | BY_NAME, PARTIAL, "ok · 2 partial shard sets (1 paired)"),
        (
            PARTIAL | UNCOUNTED,
            PARTIAL | UNCOUNTED,
            "ok · 1 partial, 1 unrecognized shard sets (1 paired)",
        ),
        (UNCOUNTED, UNCOUNTED, "ok · unrecognized shard names"),
    ],
    ids=["by-name", "one-of-two", "counts-partial-sets-only", "unrecognized"],
)
def test_the_status_mark_comes_last_and_counts_partial_sets(
    arch: Shelf, payloads: dict[str, bytes], named: dict[str, bytes], expected: str
) -> None:
    build_directory(arch.root, MIXED_ID, [("gguf", MIXED_ID, payloads)])
    pair(arch.root, request(arch, model_id=MIXED_ID, files=with_roles(named)))

    assert cell(arch, MIXED_ID) == expected
