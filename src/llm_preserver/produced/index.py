"""Every produced version's record and recipe, read once (spec 0036 criteria 18, 20).

Modelled on :func:`llm_preserver.pairings.index.scan_pairings`: a
version this tool cannot read is listed apart, never raised, and one
whose record or recipe needs a newer reader is marked ``newer`` (it is
reported, not checked; ADR 0004 rule 12). ``show`` and ``verify`` read
versions through :func:`load_version`; :func:`scan_recipes` reads them
all.
"""

from dataclasses import dataclass, field
from pathlib import Path

from pydantic import ValidationError

from llm_preserver.records import (
    RECORD_SCHEMA_VERSION,
    ModelRecord,
    load_record,
    peek_record_schema_version,
)

from .ids import ProducedId
from .recipe import Recipe, RecipeNewerError, RecipeReadError, load_recipe
from .walk import iter_produced_versions, version_label


@dataclass(frozen=True)
class IndexedVersion:
    """One readable produced version.

    Attributes:
        produced_id: The id it belongs to.
        version: Its ``N``.
        path: Its directory.
        record: Its parsed ``model-record.json``.
        recipe: Its parsed ``recipe/recipe.json``.
    """

    produced_id: ProducedId
    version: int
    path: Path
    record: ModelRecord
    recipe: Recipe

    @property
    def recipe_sha256(self) -> str:
        """The recipe SHA-256 the version's record holds, lowercase."""
        return self.record.produced.recipe_sha256.lower() if self.record.produced else ""


@dataclass(frozen=True)
class UnreadableVersion:
    """A version whose record or recipe this tool cannot read.

    Attributes:
        produced_id: The id it belongs to.
        version: Its ``N``.
        path: Its directory.
        error: Why it could not be read, one line.
        newer: True when its record or recipe needs a newer reader.
    """

    produced_id: ProducedId
    version: int
    path: Path
    error: str
    newer: bool


@dataclass
class RecipeIndex:
    """Every produced version in an archive, scanned once.

    Attributes:
        versions: The readable versions, by id then ``N``.
        unreadable: Versions that cannot be read (newer ones included).
    """

    versions: list[IndexedVersion] = field(default_factory=list)
    unreadable: list[UnreadableVersion] = field(default_factory=list)


def load_version(
    produced_id: ProducedId, version: int, path: Path
) -> IndexedVersion | UnreadableVersion:
    """Read one version's record and recipe.

    Args:
        produced_id: The id it belongs to.
        version: Its ``N``.
        path: Its directory.

    Returns:
        The readable version, or why it cannot be read.
    """

    def unreadable(error: str, *, newer: bool = False) -> UnreadableVersion:
        return UnreadableVersion(produced_id, version, path, error, newer)

    label = version_label(produced_id, version)
    try:
        record = load_record(path)
    except FileNotFoundError:
        return unreadable(f"{label} has no model-record.json")
    except (OSError, ValueError, ValidationError):
        claimed = peek_record_schema_version(path)
        if claimed is not None and claimed > RECORD_SCHEMA_VERSION:
            return unreadable(_newer_record(claimed), newer=True)
        return unreadable(f"the model-record.json of {label} cannot be read")
    if record.record_schema_version > RECORD_SCHEMA_VERSION:
        return unreadable(_newer_record(record.record_schema_version), newer=True)
    if record.produced is None or record.produced.version != version:
        return unreadable(f"the model-record.json of {label} does not describe version {version}")
    try:
        recipe = load_recipe(path)
    except RecipeNewerError as exc:
        return unreadable(str(exc), newer=True)
    except RecipeReadError as exc:
        return unreadable(str(exc))
    return IndexedVersion(produced_id, version, path, record, recipe)


def scan_recipes(root: Path, produced_id: ProducedId | None = None) -> RecipeIndex:
    """Read every produced version (or ``produced_id``'s) once.

    Args:
        root: The archive root.
        produced_id: Only this id's versions; None reads them all.

    Returns:
        The readable and unreadable versions, by id then ``N``.
    """
    index = RecipeIndex()
    for found, number, path in iter_produced_versions(root, produced_id):
        entry = load_version(found, number, path)
        if isinstance(entry, IndexedVersion):
            index.versions.append(entry)
        else:
            index.unreadable.append(entry)
    return index


def _newer_record(claimed: int) -> str:
    return (
        f"record schema {claimed} is newer than this tool's {RECORD_SCHEMA_VERSION}; "
        "upgrade llm-preserver to read it"
    )
