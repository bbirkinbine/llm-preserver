"""``remove`` keeps recipes whole (spec 0036 criterion 20).

A hub model file is pinned when any produced version's recipe names it
by (model, path) or pins it by (model, SHA-256), the two keys the
pairing guard (:mod:`llm_preserver.remove.pairing_guard`) matches, so a
superseded copy stays protected by its bytes and a replaced path by its
name. A produced version is pinned when another version's recipe takes
one of its files as an input. A pinned target refuses the whole removal
(exit 2), naming each pinning version as ``@NAMESPACE/NAME v<N>``.

A version whose record or recipe this tool cannot read, or one newer
than it, fails the removal closed (exit 1): the tool cannot prove the
target unpinned. The version being removed is the one exception: its
own recipe pins nothing it does not hold, so a damaged version stays
removable whole, as a degraded hub model does.
"""

from collections.abc import Sequence
from pathlib import Path

from llm_preserver.pairings.inputs import recorded_sha256s
from llm_preserver.produced.ids import ProducedId
from llm_preserver.produced.index import IndexedVersion, RecipeIndex, scan_recipes
from llm_preserver.produced.walk import version_label
from llm_preserver.records import ModelRecord
from llm_preserver.references import parse_file_target, split_produced_version
from llm_preserver.remove.models import PlannedFile, RemoveError, RemoveUserError


class RecipePinnedError(RemoveUserError):
    """A removal target is pinned by a produced version's recipe; the CLI exits 2.

    Attributes:
        target: What the removal targets (a model id or a version label).
        versions: The sorted ``@NAMESPACE/NAME v<N>`` labels of every
            version whose recipe pins it.
    """

    def __init__(self, target: str, versions: list[str]) -> None:
        self.target = target
        self.versions = versions
        super().__init__(
            f"refusing to remove {target}: {len(versions)} produced version(s) pin it in "
            f"their recipe ({', '.join(versions)}); nothing was removed. Remove the "
            "pinning versions first ('remove @NAMESPACE/NAME --version N')"
        )


def refuse_recipe_pinned_files(
    root: Path,
    model_id: str,
    files: Sequence[PlannedFile],
    record: ModelRecord | None,
) -> None:
    """Refuse a removal that would delete a hub file any recipe pins.

    Args:
        root: The archive root.
        model_id: The hub model the removal targets.
        files: The files the plan would delete.
        record: The model's record, for each planned file's SHA-256;
            None when it is unreadable (paths are still matched).

    Raises:
        RecipePinnedError: A recipe pins a planned file (exit 2).
        RemoveError: A version's record or recipe cannot be read or is
            newer than this tool, so no file can be proven unpinned
            (exit 1).
    """
    if not files:
        return
    index = scan_recipes(root)
    wanted = model_id.casefold()
    paths = {planned.path for planned in files}
    hashes = {} if record is None else recorded_sha256s(record)
    shas = {hashes[path] for path in paths if path in hashes}
    pinning: set[str] = set()
    for entry in index.versions:
        for home, path, sha256 in _hub_keys(entry):
            if home == wanted and (path in paths or sha256 in shas):
                pinning.add(version_label(entry.produced_id, entry.version))
    if pinning:
        raise RecipePinnedError(model_id, sorted(pinning))
    _fail_closed(index, skip=None)


def refuse_pinned_version(root: Path, produced_id: ProducedId, version: int) -> None:
    """Refuse removing a version another version's recipe takes an input from.

    Args:
        root: The archive root.
        produced_id: The id whose version is being removed.
        version: The version being removed.

    Raises:
        RecipePinnedError: Another version's recipe pins it (exit 2).
        RemoveError: Another version's record or recipe cannot be read
            or is newer than this tool (exit 1).
    """
    index = scan_recipes(root)
    target = (str(produced_id).casefold(), version)
    pinning: set[str] = set()
    for entry in index.versions:
        if (entry.produced_id, entry.version) == (produced_id, version):
            continue
        if target in _version_keys(entry):
            pinning.add(version_label(entry.produced_id, entry.version))
    if pinning:
        raise RecipePinnedError(version_label(produced_id, version), sorted(pinning))
    _fail_closed(index, skip=(produced_id, version))


def _hub_keys(entry: IndexedVersion) -> list[tuple[str, str, str]]:
    """``(hub model id casefolded, path, sha256)`` for each hub input of a recipe."""
    keys = []
    for item in entry.recipe.inputs:
        home, path = parse_file_target(item.file.target)
        if not home.startswith("@"):
            keys.append((home.casefold(), path, item.file.pin))
    return keys


def _version_keys(entry: IndexedVersion) -> set[tuple[str, int]]:
    """``(produced id casefolded, N)`` for each produced version a recipe takes input from."""
    keys = set()
    for item in entry.recipe.inputs:
        homes = [parse_file_target(item.file.target)[0]]
        if item.version is not None:
            homes.append(item.version.target)
        for home in homes:
            if home.startswith("@"):
                found, number = split_produced_version(home)
                keys.add((found.casefold(), number))
    return keys


def _fail_closed(index: RecipeIndex, skip: tuple[ProducedId, int] | None) -> None:
    """Refuse when any version but ``skip`` could not be read (exit 1), naming each."""
    blocked = [entry for entry in index.unreadable if (entry.produced_id, entry.version) != skip]
    if not blocked:
        return
    named = "; ".join(
        f"{version_label(entry.produced_id, entry.version)}: {entry.error}" for entry in blocked
    )
    raise RemoveError(
        f"refusing to remove: {len(blocked)} produced version(s) cannot be read by this "
        f"tool, so nothing can be proven unpinned by a recipe ({named}); nothing was removed"
    )
