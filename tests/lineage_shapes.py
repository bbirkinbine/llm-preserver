"""Archive shapes for the lineage-walk tests (spec 0039).

Built on the produced shelf (``produced_shapes``): ``PRODUCED_ID`` v1
admitted from the hub file ``acme/tiny-chat/gguf/tiny-chat-Q4_K_M.gguf``
is a one-hop chain whose single root is that hub file. The shelf's hub
records carry no per-file ``provenance`` (only the artifact-level
``hashed-locally``), so a root reads as ``not hub-verified (unknown)``
until :func:`set_hub_provenance` records one.

The API these helpers call (imported lazily per the ``*_shapes.py``
convention):

* ``llm_preserver.produced.chain_walk.LineageWalker(root)``, built once
  per ``show``; ``.walk(entry: IndexedVersion) -> (LineageNode,
  LineageTally)``.
* ``llm_preserver.produced.chain_nodes.LineageNode``: ``kind``
  (``"hub"`` or ``"produced"``), ``home`` (``owner/repo`` for a hub
  input, ``@NS/NAME`` for a produced one), ``path`` (the file inside
  it), ``problems`` and ``notes`` (lists of one-line texts),
  ``children`` (list of nodes, recipe input order), plus ``state``,
  ``unchecked`` and ``see_above`` (a cycle is a ``problems`` text).
* ``llm_preserver.produced.chain_nodes.LineageTally``: ``steps`` (int),
  ``roots`` and ``unverified_roots`` (sets of ``owner/repo/<path>``
  texts), ``unchecked`` (int), ``problems`` (int); built by keyword.
* ``llm_preserver.cli.show_lineage.lineage_lines(node, tally)`` and
  ``verdict_lines(tally)``: the printed lines.

:func:`chain` builds multi-hop chains (pass 2): ``@acme/a`` v1 made
from the hub Q4 file, ``@acme/b`` v1 from ``@acme/a`` v1's output,
``@acme/c`` v1 from ``@acme/b`` v1's. :func:`diamond` (pass 3) makes
``@acme/c`` v1 from both ``@acme/a`` v1 and ``@acme/b`` v1,
:func:`second_file_diamond` makes a version from two files of one
version, and :func:`plant_cycle` hand-edits a recipe into a cycle
``admit`` cannot make (walk it with :func:`bounded_walk`).
"""

import threading
from pathlib import Path

import pytest
from migrate_shapes import sha256_hex
from pairing_shapes import MODEL_ID, Shelf, set_record_file
from produced_shapes import (
    INPUT_ARG,
    OUTPUT_REL,
    PRODUCED_ID,
    admit,
    admit_request,
    make_output,
    produced_home,
    read_recipe,
    read_record,
    rewrite_recipe,
    unlock,
    version_path,
)

OTHER_SHA = "0" * 64
WRONG_SIZE = 99
FIRST = "@acme/a"
SECOND = "@acme/b"
THIRD = "@acme/c"
CHAIN = (FIRST, SECOND, THIRD)
"""Chain order: each id's v1 is made from the previous id's v1 output."""


def hub_dir(root: Path, model_id: str = MODEL_ID) -> Path:
    """``models/<owner>/<repo>`` of a hub model on the shelf."""
    return root / "models" / model_id


def produced_file(produced_id: str, version: int = 1) -> str:
    """``@NS/NAME/v<version>/OUTPUT_REL``: the recipe input naming that version's output."""
    return f"{produced_id}/v{version}/{OUTPUT_REL}"


def output_of(produced_id: str) -> bytes:
    """The bytes :func:`chain` admits as ``produced_id``'s output (distinct per id)."""
    return f"{produced_id} output bytes".encode()


def chain(arch: Shelf, tmp_path: Path, depth: int = 2) -> None:
    """Admit the first ``depth`` ids of :data:`CHAIN`, each v1 made from the one before.

    The first is made from the hub Q4 file (``INPUT_ARG``); each later
    one from the previous id's v1 output (:func:`produced_file`).
    """
    made_from = INPUT_ARG
    for produced_id in CHAIN[:depth]:
        name = produced_id.rpartition("/")[2]
        local = make_output(tmp_path, f"{name}.gguf", output_of(produced_id), f"chain-{name}")
        admit(arch.root, admit_request(arch, local, produced_id=produced_id, inputs=[made_from]))
        made_from = produced_file(produced_id)


def diamond(arch: Shelf, tmp_path: Path, *extra_inputs: str) -> None:
    """``@acme/c`` v1 made from ``@acme/a`` v1 and ``@acme/b`` v1, ``@acme/b`` from ``@acme/a``.

    Recipe input order is ``@acme/a``, ``@acme/b``, then ``extra_inputs``,
    so ``@acme/a`` v1 is expanded directly under ``@acme/c`` before it is
    reached again under ``@acme/b`` (pass 3, ``(see above)``).
    """
    chain(arch, tmp_path)
    local = make_output(tmp_path, "c.gguf", output_of(THIRD), "chain-c")
    inputs = [produced_file(FIRST), produced_file(SECOND), *extra_inputs]
    admit(arch.root, admit_request(arch, local, produced_id=THIRD, inputs=inputs))


def produced_input(root: Path, produced_id: str, version_pin: str | None = None) -> dict:
    """A recipe input naming ``produced_id`` v1's :data:`OUTPUT_REL`, pinned as ``admit`` pins it.

    The file pin is the SHA-256 of :func:`output_of` ``produced_id``; the
    version pin is the version's current recipe SHA-256 unless
    ``version_pin`` is given.
    """
    directory = version_path(root, 1, produced_id)
    record = read_record(directory)
    file_ref = {"kind": "model-file", "pin": sha256_hex(output_of(produced_id)), "ref_version": 1}
    file_ref |= {"target": produced_file(produced_id)}
    file_ref |= {"target_schema_version": record["record_schema_version"]}
    pin = version_pin or record["produced"]["recipe_sha256"]
    version_ref = {"kind": "produced", "pin": pin, "ref_version": 1, "target": f"{produced_id}/v1"}
    version_ref |= {"target_schema_version": read_recipe(directory)["schema_version"]}
    return {"file": file_ref, "version": version_ref}


def plant_cycle(root: Path, at: str, names: str) -> tuple[str, str]:
    """Hand-edit ``at`` v1's recipe so its one input is ``names`` v1's output: a cycle.

    ``names`` either is ``at`` (a version made from itself) or was made
    from ``at`` (``chain`` order), so ``at`` v1 is reached again while it
    is still being expanded. The edit is consistent (record and manifest
    re-pinned), so only the pin taken before it can see it.

    Returns:
        ``(before, after)``: ``at`` v1's recipe SHA-256 before and after
        the edit.
    """
    directory = version_path(root, 1, at)
    before = str(read_record(directory)["produced"]["recipe_sha256"])
    pinned = before if names == at else None
    after = rewrite_recipe(directory, inputs=[produced_input(root, names, pinned)])
    return before, after


def second_file_diamond(arch: Shelf, tmp_path: Path, second_rel: str, second: bytes) -> None:
    """``@acme/a`` v1 with two outputs (``OUTPUT_REL``, ``second_rel``); ``@acme/b`` v1 from both.

    ``@acme/a`` v1 is made from the hub Q4 file; ``@acme/b`` v1's recipe
    names ``OUTPUT_REL`` first.
    """
    first = make_output(tmp_path, "a.gguf", output_of(FIRST), "two-a")
    other = make_output(tmp_path, "a2.gguf", second, "two-b")
    outputs = [f"{first}:{OUTPUT_REL}", f"{other}:{second_rel}"]
    admit(arch.root, admit_request(arch, first, produced_id=FIRST, outputs=outputs))
    later = make_output(tmp_path, "b.gguf", output_of(SECOND), "two-c")
    inputs = [produced_file(FIRST), f"{FIRST}/v1/{second_rel}"]
    admit(arch.root, admit_request(arch, later, produced_id=SECOND, inputs=inputs))


def bounded_walk(root: Path, version: int, produced_id: str, seconds: int = 30) -> tuple:
    """:func:`walk`, failing the test (never hanging it) when the walk does not terminate.

    Runs in a daemon thread joined with a timeout; unbounded recursion
    (``RecursionError``) is a failure to terminate too, not a crash.
    """
    outcome: dict[str, object] = {}

    def run() -> None:
        try:
            outcome["walked"] = walk(root, version, produced_id)
        except RecursionError:
            outcome["recursed"] = True
        except BaseException as exc:  # re-raised on the test's thread below
            outcome["error"] = exc

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    thread.join(seconds)
    if thread.is_alive():
        pytest.fail(f"the walk of {produced_id} v{version} did not end within {seconds}s")
    if "recursed" in outcome:
        pytest.fail(f"the walk of {produced_id} v{version} recursed without bound")
    if "error" in outcome:
        raise outcome["error"]  # type: ignore[misc]
    return outcome["walked"]  # type: ignore[return-value]


def set_version_file(root: Path, produced_id: str, rel: str, **fields: object) -> None:
    """Overwrite fields of one file entry in ``produced_id`` v1's (locked) record."""
    directory = version_path(root, 1, produced_id)
    unlock(directory / "model-record.json")
    set_record_file(directory, rel, **fields)


def set_hub_provenance(root: Path, path: str, value: str | None) -> None:
    """Record ``value`` as the per-file ``provenance`` of ``MODEL_ID``'s ``path``.

    ``None`` writes ``null``: the "no recorded provenance" of an older
    record. The artifact-level provenance is left alone.
    """
    set_record_file(hub_dir(root), path, provenance=value)


def indexed_version(root: Path, version: int = 1, produced_id: str = PRODUCED_ID) -> object:
    """The readable ``IndexedVersion`` of ``produced_id`` v``version``, as ``show`` reads it."""
    from llm_preserver.produced.ids import ProducedId
    from llm_preserver.produced.index import scan_recipes

    index = scan_recipes(root, ProducedId.parse(produced_id))
    (entry,) = [found for found in index.versions if found.version == version]
    return entry


def walk(root: Path, version: int = 1, produced_id: str = PRODUCED_ID) -> tuple[object, object]:
    """``LineageWalker(root).walk(...)`` of one version: ``(node, tally)``."""
    from llm_preserver.produced.chain_walk import LineageWalker

    walker = LineageWalker(root)
    return walker.walk(indexed_version(root, version, produced_id))  # type: ignore[arg-type]


def rendered(root: Path, version: int = 1, produced_id: str = PRODUCED_ID) -> list[str]:
    """The ``lineage_lines`` a walk of one version prints."""
    from llm_preserver.cli.show_lineage import lineage_lines

    node, tally = walk(root, version, produced_id)
    return list(lineage_lines(node, tally))  # type: ignore[arg-type]


# --- PRODUCED_BREAKS: one break of @acme/a v1 under @acme/b v1; each returns verify's detail.


def _first_dir(root: Path) -> Path:
    return version_path(root, 1, FIRST)


def _id_missing(root: Path) -> str:
    home = produced_home(root, FIRST)
    home.rename(home.with_name("a-moved"))
    return f"{FIRST} is not an admitted produced id"


def _version_missing(root: Path) -> str:
    _first_dir(root).rename(_first_dir(root).with_name("v7"))
    return f"{FIRST} has no version v1"


def _file_not_in_record(root: Path) -> str:
    set_version_file(root, FIRST, OUTPUT_REL, path="gguf/renamed.gguf")
    return f"the record of {FIRST}/v1 holds no file at {OUTPUT_REL}"


def _file_without_sha256(root: Path) -> str:
    set_version_file(root, FIRST, OUTPUT_REL, sha256=None)
    return f"the record of {FIRST}/v1 holds no SHA-256 for {OUTPUT_REL}"


def _file_wrong_size_on_disk(root: Path) -> str:
    target = _first_dir(root) / OUTPUT_REL
    unlock(target)
    target.write_bytes(b"x" * WRONG_SIZE)
    return f"{target} is {WRONG_SIZE} bytes but its record says {len(output_of(FIRST))}"


def _recipe_bytes_tampered(root: Path) -> str:
    recipe = _first_dir(root) / "recipe" / "recipe.json"
    unlock(recipe)
    recipe.write_text("{}\n", encoding="utf-8")
    return f"{recipe} no longer matches the recipe SHA-256 its version's record holds"


def _recipe_unreadable(root: Path) -> str:
    rewrite_recipe(_first_dir(root), tool="not a reference")  # record re-pinned to match
    recipe = _first_dir(root) / "recipe" / "recipe.json"
    return f"{recipe} is not a valid recipe.json (1 problem(s); first at tool)"


def _version_pin_mismatch(root: Path) -> str:
    (pinned,) = read_recipe(version_path(root, 1, SECOND))["inputs"]
    now = rewrite_recipe(_first_dir(root), note="rewritten after b was made")
    return f"its version's recipe SHA-256 is {now}, the recipe pins {pinned['version']['pin']}"


def _file_pin_mismatch(root: Path) -> str:
    set_version_file(root, FIRST, OUTPUT_REL, sha256=OTHER_SHA)
    return f"the record holds SHA-256 {OTHER_SHA}, the recipe pins {sha256_hex(output_of(FIRST))}"


PRODUCED_BREAKS = [
    pytest.param(_id_missing, id="id-not-archived"),
    pytest.param(_version_missing, id="version-missing"),
    pytest.param(_file_not_in_record, id="file-not-in-record"),
    pytest.param(_file_without_sha256, id="file-without-sha256"),
    pytest.param(_file_wrong_size_on_disk, id="file-wrong-size-on-disk"),
    pytest.param(_recipe_bytes_tampered, id="recipe-bytes-tampered"),
    pytest.param(_recipe_unreadable, id="input-recipe-unreadable"),
    pytest.param(_version_pin_mismatch, id="version-pin-mismatch"),
    pytest.param(_file_pin_mismatch, id="file-pin-mismatch"),
]
