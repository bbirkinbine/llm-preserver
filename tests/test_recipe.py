"""The recipe, ``recipe/recipe.json`` (spec 0036 criteria 3, 4, 5, 14).

API pinned here (``llm_preserver.produced.recipe``): ``load_recipe(
version_dir) -> Recipe`` reads ``<version_dir>/recipe/recipe.json``
through the shared reader verdict (``file_versions.reader_verdict``),
as ``pairings.models.load_pairing`` does: a newer recipe that keeps
``min_reader_version`` low loads with its unknown fields ignored; any
other newer recipe raises ``RecipeNewerError`` ("upgrade"), a subclass
of ``RecipeReadError``, which an unreadable file raises.
``canonical_bytes(recipe) -> bytes`` gives the file's exact bytes and
``recipe_sha256(recipe) -> str`` their SHA-256. ``Recipe.command`` is
the command text.

Recipe fields read here: ``schema_version``, ``min_reader_version``,
``inputs`` (``{file: Reference, version: Reference | None}``), ``tool``
(a ``commit`` Reference), ``command``, ``note`` and ``licenses`` (one
entry per input model, holding the model id and its recorded license).

Expected red (test-first): ``llm_preserver.produced`` does not exist
(ModuleNotFoundError naming the planned module).
"""

import hashlib
import json
from pathlib import Path

import pytest
from migrate_shapes import Q4, Q4_REL, sha256_hex
from pairing_shapes import COMPANION_ARG, COMPANION_ID, MODEL_ID, Shelf
from produced_shapes import (
    COMMAND,
    INPUT_ARG,
    LICENSE,
    OUTPUT_REL,
    admit,
    admit_request,
    make_output,
    produced_shelf,
    read_json,
    read_record,
    version_path,
)

from llm_preserver.produced.recipe import RECIPE_MIN_READER_VERSION, RECIPE_SCHEMA_VERSION
from llm_preserver.records import load_record

NEWER_RECIPE_SCHEMA = RECIPE_SCHEMA_VERSION + 1
"""A ``recipe.json`` format one past this tool's: what a newer tool writes."""


@pytest.fixture
def arch(tmp_path: Path) -> Shelf:
    return produced_shelf(tmp_path)


def recipe_file(version_dir: Path) -> Path:
    return version_dir / "recipe" / "recipe.json"


def admitted(arch: Shelf, tmp_path: Path, **overrides: object) -> Path:
    admit(arch.root, admit_request(arch, make_output(tmp_path), **overrides))
    return version_path(arch.root)


def two_inputs(arch: Shelf) -> list[str]:
    """Inputs from two models with different licenses."""
    record = arch.root / "models" / COMPANION_ID / "model-record.json"
    record.write_text(record.read_text().replace('"apache-2.0"', '"mit"'), encoding="utf-8")
    return [COMPANION_ARG, INPUT_ARG]


def test_the_recipe_pins_each_input_by_sha256_and_its_record_schema(
    arch: Shelf, tmp_path: Path
) -> None:
    recipe = read_json(recipe_file(admitted(arch, tmp_path)))

    model_dir = arch.root / "models" / MODEL_ID
    assert recipe["inputs"] == [
        {
            "file": {
                "ref_version": 1,
                "kind": "model-file",
                "target": f"{MODEL_ID}/{Q4_REL}",
                "pin": sha256_hex(Q4),
                "target_schema_version": load_record(model_dir).record_schema_version,
            },
            "version": None,
        }
    ]


def test_the_recipe_names_the_tool_as_a_commit_reference(arch: Shelf, tmp_path: Path) -> None:
    from llm_preserver.sources.models import SOURCES_SCHEMA_VERSION

    tool = f"{arch.engine.url}@{arch.engine_sha.upper()}"

    recipe = read_json(recipe_file(admitted(arch, tmp_path, tool=tool)))

    assert recipe["tool"] == {
        "ref_version": 1,
        "kind": "commit",
        "target": arch.engine.url,
        "pin": arch.engine_sha,
        "target_schema_version": SOURCES_SCHEMA_VERSION,
    }


def test_the_recipe_carries_its_own_schema_and_min_reader_versions(
    arch: Shelf, tmp_path: Path
) -> None:
    recipe = read_json(recipe_file(admitted(arch, tmp_path)))

    assert (recipe["schema_version"], recipe["min_reader_version"]) == (
        RECIPE_SCHEMA_VERSION,
        RECIPE_MIN_READER_VERSION,
    )


def test_the_command_is_stored_verbatim(arch: Shelf, tmp_path: Path) -> None:
    assert read_json(recipe_file(admitted(arch, tmp_path)))["command"] == COMMAND


@pytest.mark.parametrize(
    ("content", "stored"),
    [
        ("./llama-quantize in out Q4_K_M\n", "./llama-quantize in out Q4_K_M"),
        ("line one\nline two\n\n", "line one\nline two\n"),
        ("no newline", "no newline"),
    ],
)
def test_a_command_file_is_stored_minus_one_trailing_newline(
    arch: Shelf, tmp_path: Path, content: str, stored: str
) -> None:
    command_file = tmp_path / "command.sh"
    command_file.write_text(content, encoding="utf-8")

    vdir = admitted(arch, tmp_path, command=None, command_file=command_file)

    assert read_json(recipe_file(vdir))["command"] == stored


def test_the_recipe_carries_the_license_of_every_input_model(arch: Shelf, tmp_path: Path) -> None:
    recipe = read_json(recipe_file(admitted(arch, tmp_path, inputs=two_inputs(arch))))

    carried = [{str(v) for v in entry.values()} for entry in recipe["licenses"]]
    assert any({MODEL_ID, LICENSE} <= values for values in carried), carried
    assert any({COMPANION_ID, "mit"} <= values for values in carried), carried


def test_the_recipe_bytes_are_sorted_indented_ascii_json_plus_a_newline(
    arch: Shelf, tmp_path: Path
) -> None:
    vdir = admitted(arch, tmp_path, note="quantized on the café box ✓")

    raw = recipe_file(vdir).read_bytes()

    assert raw.isascii()
    canonical = json.dumps(json.loads(raw), sort_keys=True, indent=2, ensure_ascii=True) + "\n"
    assert raw == canonical.encode("ascii")
    assert json.loads(raw)["note"] == "quantized on the café box ✓"


def test_every_list_in_the_recipe_is_sorted(arch: Shelf, tmp_path: Path) -> None:
    from llm_preserver.produced.recipe import canonical_bytes, load_recipe

    vdir = admitted(arch, tmp_path, inputs=two_inputs(arch))
    original = recipe_file(vdir).read_bytes()
    shuffled = {
        key: list(reversed(value)) if isinstance(value, list) else value
        for key, value in json.loads(original).items()
    }
    copy = tmp_path / "copy"
    recipe_file(copy).parent.mkdir(parents=True)
    recipe_file(copy).write_text(json.dumps(shuffled), encoding="utf-8")

    assert len(json.loads(original)["inputs"]) == 2
    assert canonical_bytes(load_recipe(copy)) == original


def test_the_same_recipe_hashes_the_same_whatever_the_id_outputs_paths_or_version(
    arch: Shelf, tmp_path: Path
) -> None:
    first = make_output(tmp_path, "a.gguf", b"first bytes", subdir="run-1")
    second = make_output(tmp_path, "b.gguf", b"second bytes", subdir="run-2")
    third = make_output(tmp_path, "c.gguf", b"third bytes", subdir="run-3")
    admit(arch.root, admit_request(arch, first, produced_id="@acme/one"))
    admit(
        arch.root,
        admit_request(arch, second, produced_id="@other/two", outputs=[f"{second}:mlx/w.bin"]),
    )
    admit(arch.root, admit_request(arch, third, produced_id="@acme/one"))

    versions = [
        version_path(arch.root, 1, "@acme/one"),
        version_path(arch.root, 1, "@other/two"),
        version_path(arch.root, 2, "@acme/one"),
    ]
    raws = {recipe_file(vdir).read_bytes() for vdir in versions}
    assert len(raws) == 1
    (raw,) = raws
    text = raw.decode("ascii")
    local_dirs = (str(first.parent), str(second.parent), str(third.parent))
    for absent in (*local_dirs, "@acme", "@other", "a.gguf", OUTPUT_REL, "mlx/w.bin"):
        assert absent not in text, absent
    digest = hashlib.sha256(raw).hexdigest()
    assert digest not in text  # the recipe never holds its own hash
    assert {read_record(vdir)["produced"]["recipe_sha256"] for vdir in versions} == {digest}


def test_recipe_sha256_is_the_hash_of_the_canonical_bytes(arch: Shelf, tmp_path: Path) -> None:
    from llm_preserver.produced.recipe import load_recipe, recipe_sha256

    vdir = admitted(arch, tmp_path)

    expected = hashlib.sha256(recipe_file(vdir).read_bytes()).hexdigest()
    assert recipe_sha256(load_recipe(vdir)) == expected


def test_a_newer_recipe_that_keeps_min_reader_low_still_loads(arch: Shelf, tmp_path: Path) -> None:
    from llm_preserver.produced.recipe import load_recipe

    content = read_json(recipe_file(admitted(arch, tmp_path)))
    content.update(
        schema_version=NEWER_RECIPE_SCHEMA, min_reader_version=1, future_field={"from": "later"}
    )
    copy = tmp_path / "copy"
    recipe_file(copy).parent.mkdir(parents=True)
    recipe_file(copy).write_text(json.dumps(content), encoding="utf-8")

    assert load_recipe(copy).command == COMMAND  # type: ignore[attr-defined]


@pytest.mark.parametrize(
    ("change", "error_name"),
    [
        ({"schema_version": NEWER_RECIPE_SCHEMA}, "RecipeNewerError"),
        (
            {"schema_version": NEWER_RECIPE_SCHEMA, "min_reader_version": NEWER_RECIPE_SCHEMA},
            "RecipeNewerError",
        ),
        (None, "RecipeReadError"),
    ],
)
def test_a_recipe_this_tool_cannot_read_raises_a_read_error(
    arch: Shelf, tmp_path: Path, change: dict | None, error_name: str
) -> None:
    from llm_preserver.produced import recipe as recipe_module

    content = read_json(recipe_file(admitted(arch, tmp_path)))
    copy = tmp_path / "copy"
    recipe_file(copy).parent.mkdir(parents=True)
    if change is None:
        recipe_file(copy).write_text("{not json", encoding="utf-8")
    else:
        content.pop("min_reader_version")
        content.update(change)
        recipe_file(copy).write_text(json.dumps(content), encoding="utf-8")

    with pytest.raises(getattr(recipe_module, error_name)) as info:
        recipe_module.load_recipe(copy)

    assert isinstance(info.value, recipe_module.RecipeReadError)
    if error_name == "RecipeNewerError":
        assert "upgrade" in str(info.value)
