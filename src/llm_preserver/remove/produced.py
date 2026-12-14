"""Planning the removal of one produced version, whole (spec 0036 criterion 20).

A version is ``models/@NAMESPACE/NAME/v<N>``: its record, its recipe,
its output files, and the copies its recipe stores (``recipe/auxiliary/``
and ``recipe/licenses/``, spec 0038), which the plan lists and counts
as recipe copies, with their recipe sizes. It changes only by being
removed whole, so the plan always covers the
whole directory, and
:func:`llm_preserver.remove.execute_removal` deletes it in the hub
model's crash-safe order (record first), then the ``@NAMESPACE/NAME``
and ``@NAMESPACE`` directories once they are empty.

A version whose own record or recipe is unreadable, damaged or newer
is still removable whole, as a degraded hub model is: its file list is
then read from disk, the outputs as unrecorded files and anything under
``recipe/auxiliary/`` or ``recipe/licenses/`` as recipe copies, each with its
size on disk. Only another version's recipe pinning it, a
pairing using one of its files (spec 0037), or a recipe or pairing that
cannot be read, blocks the removal. Removing the highest version
frees its ``N`` for the next ``admit``; every reference to a version
also pins its recipe SHA-256, so a reused ``N`` is never mistaken for
the removed one.
"""

from pathlib import Path

from llm_preserver.archive import require_archive
from llm_preserver.layout import require_migrated_archive
from llm_preserver.produced.ids import ProducedId, existing_versions, version_dir
from llm_preserver.produced.index import IndexedVersion, load_version
from llm_preserver.produced.recipe import RECIPE_DIRNAME
from llm_preserver.produced.stored_copies import is_stored_copy_path, stored_copies
from llm_preserver.records import TOOL_OWNED_ROOT_FILENAMES
from llm_preserver.remove.models import (
    PlannedFile,
    RemoveError,
    RemovePlan,
    reached_through_symlink,
)
from llm_preserver.remove.pairing_guard import refuse_paired_version
from llm_preserver.remove.recipe_guard import refuse_pinned_version


class VersionNotFound(Exception):
    """The produced id has no version ``N``; the CLI exits 2 naming the versions it has.

    Attributes:
        produced_id: The ``@NAMESPACE/NAME`` asked for.
        version: The ``N`` asked for.
        existing: The version numbers the id does have, ascending
            (empty when the archive holds no version of it).
    """

    def __init__(self, produced_id: ProducedId, version: int, existing: list[int]) -> None:
        self.produced_id = produced_id
        self.version = version
        self.existing = existing
        super().__init__(f"{produced_id} has no version v{version}")


def plan_version_removal(root: Path, produced_id: str, version: int) -> RemovePlan:
    """Plan removing one produced version whole, deleting nothing.

    Args:
        root: The archive root.
        produced_id: The ``@NAMESPACE/NAME`` id.
        version: The version ``N`` to remove.

    Returns:
        A whole-directory plan whose ``version`` is ``N``.

    Raises:
        ArchiveError: If ``root`` is not an archive this tool may touch.
        UnmigratedArchiveError: If the archive still holds pre-ADR-0003
            directories.
        RemoveError: If the id is malformed, the version is reached
            through a symlink, or another version's record or recipe
            cannot be read or is newer than this tool (exit 1).
        VersionNotFound: If the id has no version ``N``.
        RecipePinnedError: If another version's recipe pins this one
            (a ``RemoveUserError``, exit 2).
        PairedVersionError: If any pairing uses a file of the version
            (a ``RemoveUserError``, exit 2); a pairing that cannot be
            read or is newer fails it closed with ``RemoveError``.
    """
    require_archive(root)
    require_migrated_archive(root)
    try:
        parsed = ProducedId.parse(produced_id)
    except ValueError as exc:
        raise RemoveError(f"{exc}, got {produced_id!r}") from exc
    models_root = root / "models"
    if reached_through_symlink(models_root, parsed.namespace_dir, parsed.name):
        raise RemoveError(
            f"{models_root / parsed.namespace_dir / parsed.name} is (or is reached through) "
            "a symlink; refusing to remove"
        )
    directory = version_dir(root, parsed, version)
    if directory.is_symlink():
        raise RemoveError(f"{directory} is a symlink; refusing to remove")
    existing = existing_versions(root, parsed)
    if version not in existing:
        raise VersionNotFound(parsed, version, existing)
    refuse_pinned_version(root, parsed, version)
    refuse_paired_version(root, str(parsed), version)

    entry = load_version(parsed, version, directory)
    if isinstance(entry, IndexedVersion):
        files = [
            PlannedFile(item.path, item.size, unrecorded=False)
            for artifact in entry.record.artifacts
            for item in artifact.files
        ]
        files += [
            PlannedFile(copy.rel, copy.size, unrecorded=False, recipe_copy=True)
            for copy in stored_copies(entry.recipe)
        ]
    else:
        files = _disk_files(directory)
    return RemovePlan(
        model_id=str(parsed),
        whole_model=True,
        files=files,
        staging_dir=None,
        model_dir=directory,
        record_readable=isinstance(entry, IndexedVersion),
        total_size=sum(planned.size or 0 for planned in files),
        version=version,
    )


def _disk_files(directory: Path) -> list[PlannedFile]:
    """The files on disk of a version whose record or recipe cannot be read.

    Every real output file (unrecorded) and every recipe copy under
    ``recipe/auxiliary/`` or ``recipe/licenses/``, each with its size on
    disk; the record, manifest, recipe and configs are not listed.
    """
    found: list[PlannedFile] = []
    for path in sorted(directory.rglob("*")):
        if not path.is_file() or path.is_symlink():
            continue
        rel = path.relative_to(directory).as_posix()
        size = path.stat().st_size
        if is_stored_copy_path(rel):
            found.append(PlannedFile(rel, size, unrecorded=False, recipe_copy=True))
        elif rel not in TOOL_OWNED_ROOT_FILENAMES and rel.split("/", 1)[0] != RECIPE_DIRNAME:
            found.append(PlannedFile(rel, size, unrecorded=True))
    return found
