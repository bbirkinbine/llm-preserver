"""The shard-set result type, its error, and the limit on a set's size."""

from dataclasses import dataclass
from typing import Literal

MAX_SHARDS = 65_536
"""The most shards a set may need before its count is not believed.

``split.count`` is a ``uint16``, so no GGUF set can need more. File names
and indexes have no such limit, and every missing shard is listed by name,
so a hub file called ``x-1-of-999999999999.safetensors`` must not be taken
at its word.
"""

State = Literal["complete", "partial", "unrecognized"]
Source = Literal["safetensors-index", "gguf-split-count", "filename"]


class MetadataError(ValueError):
    """A shard set's metadata exists but cannot be used; the text says why."""


@dataclass(frozen=True)
class ShardSet:
    """One sharded weight set named by a record.

    Attributes:
        name: The index's path, or ``<dir>/<prefix>-*<ext>`` for a set
            found by file name; relative to the model directory.
        state: ``complete``, ``partial``, or ``unrecognized`` (names
            shaped like shards that nothing here can count).
        source: Where ``required`` comes from; None when unrecognized.
        required: How many shards the set needs; None when unrecognized.
        archived: How many of them the record names. For an unrecognized
            set, how many shard numbers the record names.
        missing: The absent shards' paths, in shard order for a set found
            by name and sorted for an index.
        names_disagree: The file names contradict ``required``: they state
            another total, or a shard number past it. ``verify`` then
            mentions the set even when it is complete (spec 0041 D7).
        note: Why better metadata was not used, or what in the names
            disagrees; None when there is nothing to say.
        held: The archived files behind each needed shard the record
            names, in shard order (by path for an index). Two files can
            carry one number. Every archived shard for an unrecognized
            set. Not published in ``--json``.
    """

    name: str
    state: State
    source: Source | None
    required: int | None
    archived: int
    missing: tuple[str, ...] = ()
    names_disagree: bool = False
    note: str | None = None
    held: tuple[tuple[str, ...], ...] = ()
