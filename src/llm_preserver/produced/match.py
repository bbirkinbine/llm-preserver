"""Identical re-admission, decided before anything is copied (spec 0036 criterion 13).

A version is "already admitted" when it holds the same recipe content
(:func:`~.recipe.identity_sha256`) and exactly these output paths and
bytes. The local outputs are hashed in place, read-only, through the
late-bound :func:`llm_preserver.hashing.sha256_of`, and only when a
version with the same recipe also records exactly these paths at these
sizes, so an agent retrying a large admission copies nothing.

A matching version is the answer only while its own outputs are still
on disk at their recorded sizes (``lstat``, no re-hash). One whose
outputs are missing or resized is "damaged": the caller writes a new
version beside it and names it, so the owner's good bytes are archived
and the damage is reported, never hidden.
"""

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from llm_preserver import hashing
from llm_preserver.records import FileEntry
from llm_preserver.verify.pairings import not_on_disk

from .checks import CheckedOutput
from .existing import SameRecipe, versions_with_identity
from .ids import ProducedId

logger = logging.getLogger(__name__)

EventSink = Callable[[str, dict[str, object]], None]


@dataclass(frozen=True)
class Match:
    """What the archive already holds for this recipe and these outputs.

    Attributes:
        intact: The version holding them, its outputs on disk as
            recorded; None when there is none.
        damaged: Versions that hold them by their records but whose
            outputs are missing or resized, ascending.
        hashes: Each output's SHA-256 as hashed in place, by its path
            inside the version; empty when no version was a candidate.
    """

    intact: int | None = None
    damaged: list[int] = field(default_factory=list)
    hashes: dict[str, str] = field(default_factory=dict)


def find_match(
    root: Path,
    produced_id: ProducedId,
    identity: str,
    outputs: list[CheckedOutput],
    on_event: EventSink | None = None,
) -> Match:
    """The version already holding this recipe and these outputs, if any.

    Args:
        root: The archive root.
        produced_id: The id being admitted.
        identity: The recipe's :func:`~.recipe.identity_sha256`.
        outputs: The checked outputs (local files, never changed).
        on_event: Receives one ``output-hash`` event per output hashed
            in place.

    Returns:
        The intact match, or the damaged ones; empty when nothing matches.

    Raises:
        OSError: A local output could not be read.
    """
    wanted_sizes = {(output.path, output.size) for output in outputs}
    candidates = [
        same
        for same in versions_with_identity(root, produced_id, identity)
        if _recorded(same, lambda entry: entry.size) == wanted_sizes
    ]
    if not candidates:
        return Match()
    hashes = {output.path: _hash_in_place(output, on_event) for output in outputs}
    wanted = set(hashes.items())
    damaged: list[int] = []
    for same in candidates:
        if _recorded(same, lambda entry: (entry.sha256 or "").lower()) != wanted:
            continue
        if _outputs_on_disk(same):
            return Match(intact=same.number, damaged=damaged, hashes=hashes)
        logger.warning("%s v%d matches but its outputs are damaged", produced_id, same.number)
        damaged.append(same.number)
    return Match(damaged=damaged, hashes=hashes)


def _recorded(same: SameRecipe, value: Callable[[FileEntry], object]) -> set[tuple[str, object]]:
    """``(path, value(entry))`` for every file the version's record holds."""
    return {
        (entry.path, value(entry)) for artifact in same.record.artifacts for entry in artifact.files
    }


def _hash_in_place(output: CheckedOutput, on_event: EventSink | None) -> str:
    """SHA-256 of the local output, read where it is (never copied, never changed)."""
    if on_event is not None:
        on_event("output-hash", {"path": output.path, "local": str(output.local)})
    return hashing.sha256_of(output.local).lower()


def _outputs_on_disk(same: SameRecipe) -> bool:
    """True when every recorded file is a regular file at its recorded size."""
    return all(
        not_on_disk(same.path, entry) is None
        for artifact in same.record.artifacts
        for entry in artifact.files
    )
