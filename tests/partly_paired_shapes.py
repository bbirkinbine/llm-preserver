"""Archive shapes for partly paired shard sets (specs 0042, 0043).

A "sharded shelf" is ``pairing_shapes.shelf`` plus two sharded hub models
holding the spec's two cases:

* ``acme/big-GGUF``: all nine shards archived. :func:`pair_most` names
  every one but shard 8.
* ``other/tables-GGUF``: shards 4 and 5 of five archived, both named by
  :func:`pair_most`; shards 1-3 were never pulled.

Payloads are ``coverage_shapes`` GGUF shards. ``remove`` also matches a
paired file by SHA-256 within one model, and two sets with the same shard
count hold the same bytes, so a second set in a model needs another count.
"""

from collections.abc import Iterable, Mapping
from pathlib import Path

import click
from coverage_shapes import gguf_set, gguf_shard, shard_name
from migrate_shapes import build_directory
from pairing_shapes import Shelf, pair, read_pairing, request, shelf, write_pairing
from produced_shapes import PRODUCED_ID, admit, admit_request, make_output
from typer.testing import CliRunner, Result

from llm_preserver.cli import app

BIG_ID = "acme/big-GGUF"
TABLES_ID = "other/tables-GGUF"
MINE = "gguf/mine"
"""The set :func:`admit_shards` gives a produced version, three shards."""

BIG_LINE = (
    "advisory: names 8 of 9 shards of acme/big-GGUF/gguf/Q8/big-Q8-*.gguf; not named: 8 (archived)"
)
TABLES_LINE = (
    "advisory: names 2 of 5 shards of other/tables-GGUF/gguf/XS/tables-*.gguf;"
    " not named: 1-3 (not archived)"
)
"""What :func:`pair_most`'s pairing reads as: spec 0042 criterion 5, verbatim."""


def big(number: int) -> str:
    """Shard ``number`` of ``BIG_ID``'s nine."""
    return shard_name("gguf/Q8/big-Q8", number, 9)


def tables(number: int) -> str:
    """Shard ``number`` of ``TABLES_ID``'s five."""
    return shard_name("gguf/XS/tables", number, 5)


BIG_JSON = {
    "model_id": BIG_ID,
    "name": "gguf/Q8/big-Q8-*.gguf",
    "required": 9,
    "named": 8,
    "not_named": [{"path": big(8), "archived": True}],
}
TABLES_JSON = {
    "model_id": TABLES_ID,
    "name": "gguf/XS/tables-*.gguf",
    "required": 5,
    "named": 2,
    "not_named": [{"path": tables(n), "archived": False} for n in (1, 2, 3)],
}
"""The same two facts as ``--json`` gives them (criterion 9)."""


def sharded_shelf(tmp_path: Path, extra: Mapping[str, bytes] | None = None) -> Shelf:
    """The module docstring's archive; ``extra`` adds payload files to ``BIG_ID``."""
    arch = shelf(tmp_path)
    nine = gguf_set("gguf/Q8/big-Q8", 9, range(1, 10))
    build_directory(arch.root, BIG_ID, [("gguf", BIG_ID, {**nine, **(extra or {})})])
    build_directory(
        arch.root, TABLES_ID, [("gguf", TABLES_ID, gguf_set("gguf/XS/tables", 5, [4, 5]))]
    )
    return arch


def most_files() -> list[str]:
    """``--file`` values naming shards 1-7 and 9 of the big set and 4-5 of the tables."""
    files = [f"{big(1)}:primary"]
    files += [f"{big(n)}:other" for n in (2, 3, 4, 5, 6, 7, 9)]
    return files + [f"{TABLES_ID}/{tables(n)}:other" for n in (4, 5)]


def with_roles(paths: Iterable[str]) -> list[str]:
    """``--file`` values for ``paths``, the first one the primary."""
    first, *others = paths
    return [f"{first}:primary", *(f"{path}:other" for path in others)]


def pair_most(arch: Shelf, **overrides: object) -> str:
    """Pair :func:`most_files` with a note; return the pairing's id."""
    fields = {"model_id": BIG_ID, "files": most_files(), "note": "ngram table from tables-GGUF"}
    made = pair(arch.root, request(arch, **{**fields, **overrides}))
    return str(made.id)  # type: ignore[attr-defined]


def admit_shards(arch: Shelf, tmp_path: Path) -> None:
    """Admit ``PRODUCED_ID`` v1 whose three outputs are the whole ``MINE`` set."""
    outputs = []
    for number in (1, 2, 3):
        local = make_output(tmp_path, f"shard-{number}.gguf", gguf_shard(number, 3))
        outputs.append(f"{local}:{shard_name(MINE, number, 3)}")
    admit(arch.root, admit_request(arch, tmp_path, outputs=outputs))


def admit_part(arch: Shelf, tmp_path: Path) -> None:
    """Admit ``PRODUCED_ID`` v1 holding only shard 2 of the three ``MINE`` needs."""
    local = make_output(tmp_path, "part.gguf", gguf_shard(2, 3))
    outputs = [f"{local}:{shard_name(MINE, 2, 3)}"]
    admit(arch.root, admit_request(arch, local, outputs=outputs))


def pair_part(arch: Shelf, note: str | None = None) -> str:
    """Pair :func:`admit_part`'s shard, filed under ``PRODUCED_ID``; return the pairing's id."""
    files = [f"v1/{shard_name(MINE, 2, 3)}:primary"]
    made = pair(arch.root, request(arch, model_id=PRODUCED_ID, files=files, note=note))
    return str(made.id)  # type: ignore[attr-defined]


def copy_pairing(arch: Shelf, pairing_id: str, day: str, note: str | None) -> str:
    """File a copy of a ``BIG_ID`` pairing made on ``day`` with ``note``; return its id.

    ``pair add`` always dates a pairing now, so an order needs a hand-dated one.
    """
    home = arch.root / "pairings" / BIG_ID
    content = read_pairing(home / pairing_id)
    copied = f"{day}-llama.cpp"
    content.update(id=copied, created_at=f"{day}T12:00:00Z", note=note)
    write_pairing(home / copied, content)
    return copied


def run(*argv: str) -> tuple[Result, str]:
    """One CLI run and its unstyled output (which already includes stderr)."""
    result = CliRunner().invoke(app, list(argv))
    return result, click.unstyle(result.output)


def named_lines(out: str) -> list[str]:
    """The criterion 5 lines of ``out``, unindented.

    ``names`` tells them from spec 0041's ``advisory: <set>: 2/5 shards``.
    """
    stripped = [line.strip() for line in out.splitlines()]
    return [line for line in stripped if line.startswith("advisory: names ")]
