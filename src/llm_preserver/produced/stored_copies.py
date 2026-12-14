"""The copies a produced version stores beside its recipe (spec 0038).

A recipe names each copy it keeps: every aux input marked ``stored``,
at :func:`~llm_preserver.produced.recipe_parts.stored_aux_rel`
(``recipe/auxiliary/<name>``), and every license copy, at its ``stored_as``
under ``recipe/licenses/``. ``verify`` checks them, ``remove`` lists
and counts them, and ``verify``'s expected set includes them; all read
them from :func:`stored_copies`, so the paths are defined once.
"""

from dataclasses import dataclass
from pathlib import PurePosixPath

from llm_preserver.produced.recipe import Recipe
from llm_preserver.produced.recipe_parts import (
    AUX_DIRNAME,
    LICENSES_DIRNAME,
    RECIPE_DIRNAME,
    stored_aux_rel,
)

STORED_COPY_DIRS = (AUX_DIRNAME, LICENSES_DIRNAME)
"""The ``recipe/`` subdirectories that hold stored copies."""


@dataclass(frozen=True)
class StoredCopy:
    """One copy a recipe says the version stores.

    Attributes:
        rel: Its path inside the version.
        size: Its size in bytes, as the recipe pins it.
        sha256: Its SHA-256, as the recipe pins it.
        always_hash: Hash it under ``--quick`` too (a license copy,
            small like a config).
    """

    rel: str
    size: int
    sha256: str
    always_hash: bool = False


def stored_copies(recipe: Recipe) -> list[StoredCopy]:
    """Every copy ``recipe`` says is stored, once per path, in path order.

    Stored aux inputs are checked like outputs; license copies are
    marked ``always_hash``. Several ``license_files`` entries may share
    one ``stored_as`` (the same file through two routes); it is listed
    once.
    """
    copies = {
        stored_aux_rel(aux.name): StoredCopy(stored_aux_rel(aux.name), aux.size, aux.sha256)
        for aux in recipe.aux
        if aux.stored
    }
    for item in recipe.license_files:
        copies.setdefault(
            item.stored_as, StoredCopy(item.stored_as, item.size, item.sha256, always_hash=True)
        )
    return sorted(copies.values(), key=lambda copy: copy.rel)


def stored_rels(recipe: Recipe) -> set[str]:
    """The paths of :func:`stored_copies`, relative to the version directory.

    The configs are not included.
    """
    return {copy.rel for copy in stored_copies(recipe)}


def is_stored_copy_path(rel: str) -> bool:
    """True for a path under ``recipe/auxiliary/`` or ``recipe/licenses/``.

    For a version whose recipe cannot be read, this is how a file on
    disk is known to be a recipe copy rather than an output.

    Args:
        rel: A path relative to the version directory.
    """
    parts = PurePosixPath(rel).parts
    return len(parts) >= 3 and parts[0] == RECIPE_DIRNAME and parts[1] in STORED_COPY_DIRS
