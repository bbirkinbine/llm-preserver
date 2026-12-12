"""What an id already holds: versions with a recipe, and leftover staging (spec 0036 12, 13, 17).

"The same recipe" is decided by :func:`~.recipe.identity_sha256`, which
ignores the input records' schema stamps and license text (criterion
13); :func:`versions_with_identity` finds the versions that hold it.
``--plan`` hashes no output, so it names the first such version
(``matches_recipe_of``) and leaves the output comparison to the real
run (:mod:`.match`).

A run killed outright can leave ``.staging/@NAMESPACE/NAME/admit-<pid>/``.
It is never deleted automatically; the next ``admit`` names it, unless
the id's claim is held by a process that may still be running, whose
staging directory is live, not left over.
"""

import logging
import re
from dataclasses import dataclass
from pathlib import Path

from llm_preserver.archive import real_subdirs
from llm_preserver.pull_claim import (
    PULL_MARKER_FILENAME,
    PullInProgressError,
    holder_may_be_running,
)
from llm_preserver.pull_marker import read_holder
from llm_preserver.records import ModelRecord

from .ids import ProducedId, existing_versions, staging_leaf, version_dir
from .index import IndexedVersion, load_version
from .recipe import identity_sha256

logger = logging.getLogger(__name__)

STAGED_RE = re.compile(r"admit-([0-9]+)")
"""A staging directory ``admit`` assembles a version in: ``admit-<pid>``."""


@dataclass(frozen=True)
class SameRecipe:
    """A version whose recipe is the same as the one being admitted.

    Attributes:
        number: Its ``N``.
        path: Its directory.
        record: Its parsed record.
    """

    number: int
    path: Path
    record: ModelRecord


def versions_with_identity(root: Path, produced_id: ProducedId, identity: str) -> list[SameRecipe]:
    """Every version of ``produced_id`` whose recipe has ``identity``, ascending.

    A version whose record or recipe cannot be read (or is newer) is
    skipped (``verify`` reports it): matching it could wrongly answer
    "already admitted".
    """
    found: list[SameRecipe] = []
    for number in existing_versions(root, produced_id):
        entry = load_version(produced_id, number, version_dir(root, produced_id, number))
        if not isinstance(entry, IndexedVersion):
            logger.warning("skipping an unreadable version while matching: %s", entry.error)
            continue
        if identity_sha256(entry.recipe) == identity:
            found.append(SameRecipe(number, entry.path, entry.record))
    return found


def leftover_staging(root: Path, produced_id: ProducedId, own_pid: int) -> list[str]:
    """Staging directories of ``produced_id`` that another (killed) run left, sorted.

    The directory of a claim holder that may still be running (another
    host, or a live pid here) is not left over and is not named.
    """
    leaf = staging_leaf(root, produced_id)
    if leaf.is_symlink() or not leaf.is_dir():
        return []
    live = _live_claim_pid(leaf, produced_id)
    return sorted(
        str(child)
        for child in real_subdirs(leaf)
        if (match := STAGED_RE.fullmatch(child.name)) is not None
        and int(match.group(1)) not in {own_pid, live}
    )


def _live_claim_pid(leaf: Path, produced_id: ProducedId) -> int | None:
    """The pid of the id's claim holder when it may still be running, else None."""
    try:
        holder = read_holder(leaf / PULL_MARKER_FILENAME, str(produced_id), activity="admit")
    except PullInProgressError:
        return None  # a marker this tool cannot judge; the claim itself reports it
    if holder is None or not holder_may_be_running(holder):
        return None
    return holder.pid
