"""Recipe schema 2: license-file entries, stored aux, and the identity projection (spec 0038).

Criterion 4: this tool writes ``recipe.json`` ``schema_version`` 2 and
``min_reader_version`` 2; the recipe gains ``license_files`` (each entry
``model_id``, ``source_path``, ``stored_as``, ``sha256``, ``size``,
``via``), defaulting to empty and sorted in the canonical form; a
schema-1 recipe (no ``license_files``) still loads, with the list empty;
``aux[].stored`` accepts ``true``. Criterion 13: ``stored_as`` is
relative to the version directory, always under ``recipe/licenses/``,
and validated like a record file path.

Criterion 1: ``identity_sha256`` drops ``schema_version``,
``min_reader_version`` and ``license_files`` (``licenses`` it already
drops; that is pinned at the ``admit`` level in
``test_admit_idempotent.py``) but keeps ``aux[].stored``.

API pinned here (``llm_preserver.produced.recipe``): ``Recipe``,
``RecipeAux``, ``RecipeInput``, the new ``RecipeLicenseFile``,
``canonical``, ``canonical_bytes``, ``identity_sha256``,
``load_recipe``, ``RECIPE_SCHEMA_VERSION`` (``RECIPE_MIN_READER_VERSION``
is pinned through the dumped default).

Expected red (test-first, pass 1): ``RecipeLicenseFile`` is missing
(``ImportError``), ``Recipe`` has no ``license_files`` (``AttributeError``),
the constants are 1 and the identity counts the schema stamps
(``AssertionError``), and ``RecipeAux`` refuses ``stored=True``
(pydantic ``ValidationError``: the model still pins ``Literal[False]``).
"""

import json
from pathlib import Path

import pytest

from llm_preserver.produced.recipe import (
    RECIPE_SCHEMA_VERSION,
    Recipe,
    RecipeAux,
    RecipeInput,
    canonical_bytes,
    identity_sha256,
    load_recipe,
)
from llm_preserver.references import Reference

INPUT_SHA = "a" * 64
TOOL_SHA = "b" * 40
LICENSE_SHA = "c" * 64
STORED_AS = "recipe/licenses/acme--tiny-chat/LICENSE"


def make_recipe(**overrides: object) -> Recipe:
    """A valid recipe at this tool's schema, with ``overrides``."""
    fields: dict[str, object] = {
        "schema_version": RECIPE_SCHEMA_VERSION,
        "inputs": [
            RecipeInput(
                file=Reference(
                    kind="model-file",
                    target="acme/tiny-chat/tiny-chat-Q4_K_M.gguf",
                    pin=INPUT_SHA,
                    target_schema_version=7,
                )
            )
        ],
        "tool": Reference(
            kind="commit",
            target="https://example.invalid/ggml-org/llama.cpp.git",
            pin=TOOL_SHA,
            target_schema_version=2,
        ),
        "command": "./llama-quantize in out Q4_K_M",
    }
    fields.update(overrides)
    return Recipe(**fields)  # type: ignore[arg-type]


def license_file(**overrides: object) -> object:
    """A ``RecipeLicenseFile`` for ``acme/tiny-chat``'s ``LICENSE``, with ``overrides``."""
    from llm_preserver.produced.recipe import RecipeLicenseFile

    fields: dict[str, object] = {
        "model_id": "acme/tiny-chat",
        "source_path": "LICENSE",
        "stored_as": STORED_AS,
        "sha256": LICENSE_SHA,
        "size": 11357,
        "via": None,
    }
    fields.update(overrides)
    return RecipeLicenseFile(**fields)  # type: ignore[arg-type]


def write_recipe(version_dir: Path, content: dict) -> None:
    path = version_dir / "recipe" / "recipe.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps(content), encoding="utf-8")


# --- Schema 2 and its new field. ---


def test_a_new_recipe_is_schema_2_needing_reader_2_with_an_empty_license_files_list() -> None:
    dumped = json.loads(canonical_bytes(make_recipe()))

    assert (dumped["schema_version"], dumped["min_reader_version"]) == (2, 2)
    assert dumped["license_files"] == []


def test_license_files_sort_in_the_canonical_form() -> None:
    first = license_file()
    second = license_file(
        model_id="other/tiny-chat-GGUF",
        stored_as="recipe/licenses/other--tiny-chat-GGUF/LICENSE.md",
        source_path="LICENSE.md",
        via="@acme/tiny-chat-q4/v1",
    )

    forward = json.loads(canonical_bytes(make_recipe(license_files=[first, second])))
    backward = json.loads(canonical_bytes(make_recipe(license_files=[second, first])))

    assert len(forward["license_files"]) == 2
    assert forward["license_files"] == backward["license_files"]


def test_a_schema_1_recipe_without_license_files_loads_with_an_empty_list(tmp_path: Path) -> None:
    content = json.loads(canonical_bytes(make_recipe()))
    content.pop("license_files", None)
    content.update(schema_version=1, min_reader_version=1)  # as 0.4.0 wrote it
    write_recipe(tmp_path, content)

    loaded = load_recipe(tmp_path)

    assert loaded.schema_version == 1
    assert loaded.license_files == []  # type: ignore[attr-defined]


@pytest.mark.parametrize(
    ("stored_as", "via"),
    [
        (STORED_AS, None),
        ("recipe/licenses/acme--tiny-chat/0123456789ab/docs/LICENSE.txt", "@acme/tiny-chat-q4/v1"),
    ],
    ids=["direct", "carried-collision-path"],
)
def test_a_license_file_entry_under_recipe_licenses_round_trips_through_the_file(
    tmp_path: Path, stored_as: str, via: str | None
) -> None:
    entry = license_file(stored_as=stored_as, via=via)
    write_recipe(tmp_path, json.loads(canonical_bytes(make_recipe(license_files=[entry]))))

    loaded = load_recipe(tmp_path)

    assert loaded.license_files == [entry]  # type: ignore[attr-defined]
    (only,) = loaded.license_files  # type: ignore[attr-defined]
    assert (only.stored_as, only.via, only.sha256) == (stored_as, via, LICENSE_SHA)


@pytest.mark.parametrize(
    "stored_as",
    [
        "/recipe/licenses/acme--tiny-chat/LICENSE",
        "recipe/licenses/../configs/LICENSE",
        "recipe/licenses/acme--tiny-chat/../../aux/LICENSE",
        "recipe\\licenses\\acme--tiny-chat\\LICENSE",
        "recipe/licenses/acme--tiny-chat/LICENSE\nforged",
        "recipe/configs/LICENSE",
        "recipe/licenses-old/LICENSE",
        "recipe/licenses",
        "LICENSE",
        "",
    ],
    ids=[
        "absolute",
        "dotdot-out",
        "dotdot-deep",
        "backslash",
        "control-char",
        "configs-dir",
        "prefix-lookalike",
        "the-dir-itself",
        "version-top",
        "empty",
    ],
)
def test_a_license_file_stored_outside_recipe_licenses_is_refused(stored_as: str) -> None:
    with pytest.raises(ValueError, match=r"stored_as|recipe/licenses|path"):
        license_file(stored_as=stored_as)


# --- The identity projection. ---


@pytest.mark.parametrize(
    ("older", "newer"),
    [
        ({"schema_version": 1}, {"schema_version": 2}),
        ({"min_reader_version": 1}, {"min_reader_version": 2}),
        (
            {"schema_version": 1, "min_reader_version": 1},
            {"schema_version": 2, "min_reader_version": 2},
        ),
    ],
    ids=["schema-version", "min-reader-version", "0.4.0-against-this-tool"],
)
def test_the_identity_ignores_the_recipe_format_versions(
    older: dict[str, int], newer: dict[str, int]
) -> None:
    assert identity_sha256(make_recipe(**older)) == identity_sha256(make_recipe(**newer))


def test_the_identity_ignores_the_copied_license_files() -> None:
    with_copies = make_recipe(license_files=[license_file()])

    assert identity_sha256(with_copies) == identity_sha256(make_recipe())
    assert canonical_bytes(with_copies) != canonical_bytes(make_recipe())  # still stored


def test_storing_an_aux_input_changes_the_identity() -> None:
    def with_aux(stored: bool) -> Recipe:
        aux = RecipeAux(name="imatrix.dat", sha256="d" * 64, size=1024, stored=stored)  # type: ignore[arg-type]
        return make_recipe(aux=[aux])

    hash_only, stored = with_aux(False), with_aux(True)

    assert stored.aux[0].stored is True
    assert identity_sha256(stored) != identity_sha256(hash_only)
