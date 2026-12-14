"""``admit --input @NAMESPACE/NAME/v<N>/PATH``: a file of a produced version (spec 0036 3).

New models are made from archived ones, so a recipe may name a file of
an admitted version and the chain stays checkable back to the hub. Such
an input is checked as a hub input is: in the version's record with a
SHA-256 (else exit 2), on disk as a regular file of the recorded size
(else exit 5). The version's ``recipe/recipe.json`` is re-hashed (it is
small) against the SHA-256 its record holds: a mismatch is exit 5. An
id or version that is not archived, spelled exactly, is exit 2. A
version whose record or recipe needs a newer reader stops the run with
:class:`InputVersionNewerError` (exit 1, "upgrade llm-preserver"), as
the ``pair`` commands stop on a newer file; it is raised, not collected.

The recipe input pins the file (a ``model-file`` reference) and the
version (a ``produced`` reference pinned by its recipe SHA-256), and the
version's recipe licenses are carried forward, each marked ``via`` the
version (ADR 0006 rule 6; decision D2), with the license files its
recipe lists (spec 0038), which ``admit`` copies from the version.
"""

import hashlib
import logging
from dataclasses import dataclass
from pathlib import Path

from pydantic import ValidationError

from llm_preserver.pairings.file_entries import check_entry_on_disk, find_file_entry
from llm_preserver.pairings.problems import Findings
from llm_preserver.records import (
    RECORD_SCHEMA_VERSION,
    ModelRecord,
    load_record,
    peek_record_schema_version,
)
from llm_preserver.references import Reference, parse_file_target, split_produced_version
from llm_preserver.sources.errors import SourceArchiveError

from .checked_input import CheckedInput
from .ids import ProducedId, archived_case_variant, existing_versions, produced_ids, version_dir
from .recipe import (
    MAX_RECIPE_BYTES,
    Recipe,
    RecipeLicense,
    RecipeNewerError,
    RecipeReadError,
    load_recipe,
    recipe_path,
)

logger = logging.getLogger(__name__)

FORM = "an input from a produced version is @NAMESPACE/NAME/v<N>/PATH"


class InputVersionNewerError(SourceArchiveError):
    """An input's produced version needs a newer reader than this tool (exit 1)."""


def check_produced_input(
    root: Path, text: str, name: str, findings: Findings
) -> CheckedInput | None:
    """Resolve and check one ``@NAMESPACE/NAME/v<N>/PATH`` input; problems are collected.

    Args:
        root: The archive root.
        text: The ``--input`` value.
        name: How problems name it (``--input TEXT``).
        findings: Where problems are collected.

    Returns:
        The checked input, or None when it has a problem.

    Raises:
        InputVersionNewerError: The version's record or recipe needs a
            newer reader (exit 1, "upgrade llm-preserver").
    """
    try:
        home, path = parse_file_target(text)
        id_text, number = split_produced_version(home)
        produced_id = ProducedId.parse(id_text)
    except ValueError:
        findings.add(2, name, FORM)
        return None
    resolved = _resolve_version(root, produced_id, number, name, findings)
    if resolved is None:
        return None
    vdir, record, recipe_sha256 = resolved
    entry = find_file_entry(record, path)
    if entry is None or entry.sha256 is None:
        missing = "no file at" if entry is None else "no SHA-256 for"
        findings.add(2, name, f"the record of {home} holds {missing} {path}")
        return None
    before = len(findings.problems)
    check_entry_on_disk(name, entry, vdir / path, findings)
    _check_recipe_bytes(vdir, recipe_sha256, name, findings)
    if len(findings.problems) > before:
        return None
    recipe = _load_version_recipe(vdir, name, findings)
    if recipe is None:
        return None
    return CheckedInput(
        target=text,
        sha256=entry.sha256.lower(),
        record_schema_version=record.record_schema_version,
        licenses=tuple(
            RecipeLicense(model_id=lic.model_id, license=lic.license, via=home)
            for lic in recipe.licenses
        ),
        version=Reference(
            kind="produced",
            target=home,
            pin=recipe_sha256,
            target_schema_version=recipe.schema_version,
        ),
        version_dir=vdir,
        license_files=tuple(recipe.license_files),
    )


@dataclass(frozen=True)
class CheckedVersion:
    """A produced version whose record and recipe passed the version-level checks.

    Attributes:
        path: The version directory.
        record: Its parsed ``model-record.json``.
        recipe: Its parsed ``recipe/recipe.json``.
        recipe_sha256: The recipe SHA-256 its record holds (lowercase),
            which the recipe bytes were re-hashed against.
    """

    path: Path
    record: ModelRecord
    recipe: Recipe
    recipe_sha256: str


def check_version(root: Path, home: str, name: str, findings: Findings) -> CheckedVersion | None:
    """The version-level checks of an ``@NAMESPACE/NAME/v<N>`` home; problems are collected.

    The same checks :func:`check_produced_input` makes of a version
    (archived and spelled exactly, a readable produced record, recipe
    bytes matching the record, a readable recipe), without the file
    checks, so the lineage walk (spec 0039) can make them once per
    version and the file checks once per input.

    Args:
        root: The archive root.
        home: ``@NAMESPACE/NAME/v<N>``.
        name: How problems name it.
        findings: Where problems are collected.

    Returns:
        The checked version, or None when it has a problem.

    Raises:
        InputVersionNewerError: The version's record or recipe needs a
            newer reader.
    """
    try:
        id_text, number = split_produced_version(home)
        produced_id = ProducedId.parse(id_text)
    except ValueError:
        findings.add(2, name, FORM)
        return None
    resolved = _resolve_version(root, produced_id, number, name, findings)
    if resolved is None:
        return None
    vdir, record, recipe_sha256 = resolved
    before = len(findings.problems)
    _check_recipe_bytes(vdir, recipe_sha256, name, findings)
    if len(findings.problems) > before:
        return None
    recipe = _load_version_recipe(vdir, name, findings)
    if recipe is None:
        return None
    return CheckedVersion(vdir, record, recipe, recipe_sha256)


def _resolve_version(
    root: Path, produced_id: ProducedId, number: int, name: str, findings: Findings
) -> tuple[Path, ModelRecord, str] | None:
    """The archived version's directory, produced record, and recorded recipe SHA-256.

    Raises:
        InputVersionNewerError: The record needs a newer reader.
    """
    vdir = _admitted_version(root, produced_id, number, name, findings)
    record = _version_record(vdir, name, findings) if vdir is not None else None
    if vdir is None or record is None or record.produced is None:
        return None
    return vdir, record, record.produced.recipe_sha256.lower()


def _load_version_recipe(vdir: Path, name: str, findings: Findings) -> Recipe | None:
    """The version's recipe; an unreadable one is an exit-2 problem.

    Raises:
        InputVersionNewerError: The recipe needs a newer reader.
    """
    try:
        return load_recipe(vdir)
    except RecipeNewerError as exc:
        raise InputVersionNewerError(f"{name}: {exc}") from exc
    except RecipeReadError as exc:
        findings.add(2, name, str(exc))
        return None


def _admitted_version(
    root: Path, produced_id: ProducedId, number: int, name: str, findings: Findings
) -> Path | None:
    """The version directory, when the id (spelled exactly) and version are archived."""
    if produced_id not in produced_ids(root):
        variant = archived_case_variant(root, produced_id)
        detail = (
            f"the archive spells it {variant}; use that spelling"
            if variant is not None
            else f"{produced_id} is not an admitted produced id"
        )
        findings.add(2, name, detail)
        return None
    if number not in existing_versions(root, produced_id):
        findings.add(2, name, f"{produced_id} has no version v{number}")
        return None
    return version_dir(root, produced_id, number)


def _version_record(vdir: Path, name: str, findings: Findings) -> ModelRecord | None:
    """The version's record, or None (an exit-2 problem) when it cannot be read.

    Raises:
        InputVersionNewerError: The record needs a newer reader.
    """
    try:
        record = load_record(vdir)
    except FileNotFoundError:
        findings.add(2, name, f"{vdir} has no model-record.json")
        return None
    except (OSError, ValueError, ValidationError) as exc:
        _refuse_newer_record(vdir, name, peek_record_schema_version(vdir))
        logger.warning("cannot read the record of %s: %s", vdir, exc)
        findings.add(2, name, f"the model-record.json in {vdir} cannot be read")
        return None
    _refuse_newer_record(vdir, name, record.record_schema_version)
    if record.produced is None:
        findings.add(2, name, f"the record in {vdir} is not a produced version's record")
        return None
    return record


def _refuse_newer_record(vdir: Path, name: str, claimed: int | None) -> None:
    """Raise when the version's record needs a newer reader than this tool."""
    if claimed is not None and claimed > RECORD_SCHEMA_VERSION:
        raise InputVersionNewerError(
            f"{name}: the model-record.json in {vdir} has record schema {claimed}, newer "
            f"than this tool's {RECORD_SCHEMA_VERSION}; upgrade llm-preserver to read it"
        )


def _check_recipe_bytes(vdir: Path, recorded: str, name: str, findings: Findings) -> None:
    """Re-hash the version's ``recipe/recipe.json``; a mismatch is code 5."""
    path = recipe_path(vdir)
    try:
        if path.is_symlink() or path.stat().st_size > MAX_RECIPE_BYTES:
            findings.add(5, name, f"{path} is a symlink or implausibly large")
            return
        actual = hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError as exc:
        findings.add(5, name, f"cannot read {path}: {exc.strerror or exc}")
        return
    if actual != recorded:
        findings.add(
            5, name, f"{path} no longer matches the recipe SHA-256 its version's record holds"
        )
