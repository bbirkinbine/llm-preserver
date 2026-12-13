"""The recipe, ``recipe/recipe.json``: how a produced version was made (specs 0036 14, 0038).

The recipe pins every input by SHA-256 (a ``model-file``
:class:`~llm_preserver.references.Reference` each), names the tool as a
``commit`` reference, and carries the command verbatim, the configs and
auxiliary inputs by SHA-256 (each aux input marked ``stored`` when a
copy is kept), ``reproducible``, the note, the license of every input
model as its record states it (ADR 0006 rule 6; carried, never judged),
and, from schema 2 (spec 0038), the license files copied into
``recipe/licenses/``.

The canonical bytes are exactly the file's bytes: sorted-key,
two-space-indented, ASCII-escaped JSON plus a newline (the
``pairing.json`` writer's form), with every list sorted. The recipe
holds no timestamp, version number, id, output list or local path, so
the same recipe always hashes the same; that SHA-256 is the version's
identity with its number, and the version's record stores it.

``min_reader_version`` (ADR 0004 rule 12) is read through the shared
:func:`~llm_preserver.file_versions.reader_verdict`, as
:func:`llm_preserver.pairings.models.load_pairing` reads ``pairing.json``.
"""

import hashlib
import json
from pathlib import Path
from typing import Literal

from pydantic import Field, ValidationError

from llm_preserver.file_versions import reader_verdict
from llm_preserver.produced.recipe_parts import (
    AUX_DIRNAME,
    LICENSES_DIRNAME,
    RECIPE_DIRNAME,
    RecipeAux,
    RecipeConfig,
    RecipeInput,
    RecipeLicense,
    RecipeLicenseFile,
    StrictModel,
    stored_aux_rel,
)
from llm_preserver.references import Reference

__all__ = [
    "AUX_DIRNAME",
    "CONFIGS_DIRNAME",
    "LICENSES_DIRNAME",
    "MAX_CONFIG_BYTES",
    "MAX_RECIPE_BYTES",
    "RECIPE_DIRNAME",
    "RECIPE_FILENAME",
    "RECIPE_MIN_READER_VERSION",
    "RECIPE_SCHEMA_VERSION",
    "Recipe",
    "RecipeAux",
    "RecipeConfig",
    "RecipeInput",
    "RecipeLicense",
    "RecipeLicenseFile",
    "RecipeNewerError",
    "RecipeReadError",
    "Reproducible",
    "canonical",
    "canonical_bytes",
    "identity_sha256",
    "load_recipe",
    "recipe_path",
    "recipe_sha256",
    "stored_aux_rel",
]

RECIPE_SCHEMA_VERSION = 2
"""The ``recipe.json`` format this tool reads and writes.

Schema 2 (spec 0038) adds ``license_files`` and lets ``aux[].stored``
be true; a schema-1 recipe still loads, with ``license_files`` empty.
"""

RECIPE_MIN_READER_VERSION = 2
"""The ``min_reader_version`` this tool writes: a schema-1 reader must
not read a recipe whose stored copies it would report as unrecorded."""

MAX_CONFIG_BYTES = 1024 * 1024
"""A config is at most 1 MiB: what ``admit`` accepts and every reader reads (criterion 6)."""

MAX_RECIPE_BYTES = 8 * 1024 * 1024
"""The largest ``recipe.json`` any reader reads, and so the largest ``admit`` writes.

Above the 1 MiB command limit (criterion 5) with room for its JSON
escaping (up to six bytes per character) and a note; ``admit`` refuses
a recipe whose canonical bytes exceed it, so every reader reads
whatever ``admit`` wrote (criterion 6).
"""

RECIPE_FILENAME = "recipe.json"
CONFIGS_DIRNAME = "configs"

Reproducible = Literal["deterministic", "nondeterministic", "unknown"]

_NOT_IDENTITY = ("schema_version", "min_reader_version", "licenses", "license_files")
"""Top-level recipe keys :func:`identity_sha256` drops."""


class RecipeReadError(Exception):
    """A ``recipe.json`` that cannot be read or is not a valid recipe."""


class RecipeNewerError(RecipeReadError):
    """A ``recipe.json`` that needs a newer reader than this tool."""


class Recipe(StrictModel):
    """The whole ``recipe/recipe.json``.

    Attributes:
        schema_version: This file's format version.
        min_reader_version: The oldest format a reader must understand.
        inputs: The pinned inputs.
        tool: The tool's source and commit, a ``commit`` reference.
        command: The command, verbatim, never parsed.
        configs: Config files the command read.
        aux: Auxiliary inputs, recorded by hash.
        reproducible: The owner's claim; recorded, never checked.
        note: Free text, verbatim; None when not given.
        licenses: Every input model's license.
        license_files: The input models' license files copied into
            ``recipe/licenses/`` (schema 2); empty in a schema-1 recipe.
    """

    schema_version: int = Field(strict=True, ge=1)
    min_reader_version: int = Field(default=RECIPE_MIN_READER_VERSION, strict=True, ge=1)
    inputs: list[RecipeInput]
    tool: Reference
    command: str
    configs: list[RecipeConfig] = Field(default_factory=list)
    aux: list[RecipeAux] = Field(default_factory=list)
    reproducible: Reproducible = "unknown"
    note: str | None = None
    licenses: list[RecipeLicense] = Field(default_factory=list)
    license_files: list[RecipeLicenseFile] = Field(default_factory=list)


def canonical(recipe: Recipe) -> Recipe:
    """``recipe`` with every list sorted, so equal recipes serialize equally."""
    return recipe.model_copy(
        update={
            "inputs": sorted(recipe.inputs, key=lambda item: item.model_dump_json()),
            "configs": sorted(recipe.configs, key=lambda item: item.model_dump_json()),
            "aux": sorted(recipe.aux, key=lambda item: item.model_dump_json()),
            "licenses": sorted(recipe.licenses, key=lambda item: item.model_dump_json()),
            "license_files": sorted(recipe.license_files, key=lambda item: item.model_dump_json()),
        }
    )


def canonical_bytes(recipe: Recipe) -> bytes:
    """The exact bytes of ``recipe/recipe.json``."""
    content = canonical(recipe).model_dump(mode="json")
    return (json.dumps(content, sort_keys=True, indent=2, ensure_ascii=True) + "\n").encode("ascii")


def recipe_sha256(recipe: Recipe) -> str:
    """SHA-256 of :func:`canonical_bytes`: the recipe's identity."""
    return hashlib.sha256(canonical_bytes(recipe)).hexdigest()


def identity_sha256(recipe: Recipe) -> str:
    """SHA-256 of the recipe content that decides "the same recipe" (specs 0036 13, 0038 1).

    The canonical form with every reference's ``target_schema_version``
    zeroed (each input file, each input version, and the tool commit),
    and ``schema_version``, ``min_reader_version``, ``licenses`` and
    ``license_files`` dropped from the dumped content: they change when
    an input record is re-saved (a schema stamp, a license respelled),
    a later tool stamps a newer ``sources.json`` or ``recipe.json``
    format, or a license file is copied, and none of that must ever
    duplicate a version. ``aux[].stored`` stays: storing an aux input
    is a different recipe. The stored recipe keeps them all;
    :func:`recipe_sha256` stays the hash of the stored bytes.
    """

    def unstamped(ref: Reference | None) -> Reference | None:
        return None if ref is None else ref.model_copy(update={"target_schema_version": 0})

    projected = recipe.model_copy(
        update={
            "inputs": [
                item.model_copy(
                    update={"file": unstamped(item.file), "version": unstamped(item.version)}
                )
                for item in recipe.inputs
            ],
            "tool": unstamped(recipe.tool),
        }
    )
    content = canonical(projected).model_dump(mode="json")
    for key in _NOT_IDENTITY:
        content.pop(key, None)
    dumped = json.dumps(content, sort_keys=True, indent=2, ensure_ascii=True) + "\n"
    return hashlib.sha256(dumped.encode("ascii")).hexdigest()


def recipe_path(version_dir: Path) -> Path:
    """``<version_dir>/recipe/recipe.json``."""
    return version_dir / RECIPE_DIRNAME / RECIPE_FILENAME


def load_recipe(version_dir: Path) -> Recipe:
    """Read and validate ``<version_dir>/recipe/recipe.json``.

    Raises:
        RecipeNewerError: It needs a newer reader than this tool.
        RecipeReadError: It is missing, a symlink, implausibly large,
            not JSON, or not a valid recipe.
    """
    path = recipe_path(version_dir)
    try:
        if path.is_symlink():
            raise RecipeReadError(f"{path} is a symlink; refusing to read it")
        if path.stat().st_size > MAX_RECIPE_BYTES:
            raise RecipeReadError(f"{path} is implausibly large; refusing to read it")
        loaded: object = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise RecipeReadError(f"cannot read {path}: {exc}") from exc
    verdict = reader_verdict(loaded, RECIPE_SCHEMA_VERSION)
    if verdict == "newer":
        raise _newer_error(path, loaded)
    try:
        if verdict == "readable":
            return Recipe.model_validate(loaded, extra="ignore")
        return Recipe.model_validate(loaded)
    except ValidationError as exc:
        if verdict == "readable":
            raise _newer_error(path, loaded) from exc
        errors = exc.errors(include_input=False, include_url=False)
        where = ".".join(str(part) for part in errors[0]["loc"]) if errors else "<root>"
        raise RecipeReadError(
            f"{path} is not a valid recipe.json ({len(errors)} problem(s); first at {where})"
        ) from exc


def _newer_error(path: Path, loaded: object) -> RecipeNewerError:
    """The "newer than this tool, upgrade" report for ``path``."""
    claimed = loaded.get("schema_version") if isinstance(loaded, dict) else None
    return RecipeNewerError(
        f"{path} has schema_version {claimed}, newer than this tool's "
        f"{RECIPE_SCHEMA_VERSION}; upgrade llm-preserver to read it"
    )
