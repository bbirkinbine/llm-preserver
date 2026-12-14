"""The parts of a recipe: inputs, configs, aux inputs, licenses (specs 0036 14, 0038).

:mod:`llm_preserver.produced.recipe` holds the whole
:class:`~llm_preserver.produced.recipe.Recipe` and re-exports these, so
callers import them from either module.
"""

from pathlib import PurePosixPath

from pydantic import BaseModel, ConfigDict, field_validator

from llm_preserver.records.file_entry import FileEntry
from llm_preserver.references import Reference

RECIPE_DIRNAME = "recipe"
AUX_DIRNAME = "auxiliary"
"""Stored aux inputs live under ``recipe/auxiliary/`` (spec 0038).

Not ``aux``: that is a reserved Windows device name, which an SMB
server lists under a mangled name (see :mod:`llm_preserver.reserved_names`).
"""
LICENSES_DIRNAME = "licenses"
"""License copies live under ``recipe/licenses/`` (spec 0038)."""


def stored_aux_rel(name: str) -> str:
    """``recipe/auxiliary/<name>``: where a stored aux input's copy is, inside the version."""
    return f"{RECIPE_DIRNAME}/{AUX_DIRNAME}/{name}"


class StrictModel(BaseModel):
    """The base of every recipe model: unknown keys refused, instances frozen."""

    model_config = ConfigDict(extra="forbid", frozen=True)


class RecipeInput(StrictModel):
    """One pinned input.

    Attributes:
        file: The ``model-file`` reference naming and pinning the file.
        version: For a file of a produced version, that version's
            reference pinned by its recipe SHA-256; None for a hub file.
    """

    file: Reference
    version: Reference | None = None


class RecipeConfig(StrictModel):
    """A config file the command read, stored under ``recipe/configs/``.

    Attributes:
        name: Its base name.
        sha256: SHA-256 of its bytes.
    """

    name: str
    sha256: str


class RecipeAux(StrictModel):
    """An auxiliary input (imatrix, calibration set), recorded by hash.

    Attributes:
        name: Its base name.
        sha256: SHA-256 of its bytes.
        size: Its size in bytes.
        stored: True when a copy is kept under ``recipe/auxiliary/<name>``
            (``admit --store-aux``, spec 0038); False when only its
            hash is recorded (ADR 0006 rule 3). Part of the recipe's
            identity.
    """

    name: str
    sha256: str
    size: int
    stored: bool = False


class RecipeLicense(StrictModel):
    """One input model's license, as its record states it.

    Attributes:
        model_id: The input model's id.
        license: Its record's license; None when it records none.
        via: For a license carried through a produced input, that
            version (``@NS/NAME/v<N>``); None for a direct input.
    """

    model_id: str
    license: str | None
    via: str | None = None


class RecipeLicenseFile(StrictModel):
    """A copy of an input model's license file, stored with the version (spec 0038).

    Attributes:
        model_id: The hub model whose license file this is.
        source_path: The file's path inside that model's directory, as
            its record lists it.
        stored_as: Where the copy is, relative to the version
            directory; always under ``recipe/licenses/``.
        sha256: SHA-256 of its bytes.
        size: Its size in bytes.
        via: For a copy carried through a produced input, that version
            (``@NS/NAME/v<N>``); None for a direct input.
    """

    model_id: str
    source_path: str
    stored_as: str
    sha256: str
    size: int
    via: str | None = None

    @field_validator("stored_as")
    @classmethod
    def _stored_under_recipe_licenses(cls, value: str) -> str:
        """Apply the record file-path rules, then require ``recipe/licenses/<path>``.

        Raises:
            ValueError: The path is empty, absolute, has a ``..``
                segment, a backslash or a control character, is not in
                normal form, or is not a file under ``recipe/licenses/``.
        """
        FileEntry._path_stays_in_model_dir(value)
        path = PurePosixPath(value)
        if str(path) != value:
            raise ValueError(f"stored_as must be a normalized path, got {value!r}")
        if path.parts[:2] != (RECIPE_DIRNAME, LICENSES_DIRNAME) or len(path.parts) < 3:
            raise ValueError(
                f"stored_as must name a file under {RECIPE_DIRNAME}/{LICENSES_DIRNAME}/, "
                f"got {value!r}"
            )
        return value
