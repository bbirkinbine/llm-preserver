"""Which pairings name a shard set (spec 0043 criteria 1-3).

The other direction of :mod:`.partly_paired`: from a set a record holds in
part to the pairings that use what it holds. A pairing names a set when it
names at least one archived shard of it and none of the missing ones; one
that names a missing shard needs a file the archive lacks, so it cannot
account for the gap. Derived from one scan, never stored. Reads nothing.
"""

from dataclasses import dataclass

from llm_preserver.coverage import ShardSet

from .index import IndexedPairing, PairingIndex, newest_first


@dataclass(frozen=True)
class SetNaming:
    """What the archive's pairings say about one shard set.

    Attributes:
        pairings: Those naming the set: the newest one with a note (else
            the newest one) first, then the rest, newest first.
        names_missing: Some pairing names a shard the record lacks.
        names_index: Some pairing names the safetensors index the set is
            called by. An index asks for every shard, so that does not
            count as naming the set.
        all_read: Every pairing in the archive could be read.
    """

    pairings: tuple[IndexedPairing, ...]
    names_missing: bool
    names_index: bool
    all_read: bool

    @property
    def certain_none(self) -> bool:
        """No pairing names the set's index or any shard of it, archived or missing."""
        return self.all_read and not (self.pairings or self.names_missing or self.names_index)


def naming_of(index: PairingIndex | None, home: str, shard_set: ShardSet) -> SetNaming:
    """The pairings naming ``shard_set``, wherever they are filed.

    Args:
        index: The archive's pairings, or None when they could not be read.
        home: Whose set it is: ``<owner>/<repo>``, or
            ``@NAMESPACE/NAME/v<N>`` for a produced version (the form
            pairing targets use, any case).
        shard_set: The set, as derived from the record of ``home``.
    """
    if index is None:
        return SetNaming((), names_missing=False, names_index=False, all_read=False)
    held = {path for paths in shard_set.held for path in paths}
    missing = set(shard_set.missing)
    naming: list[IndexedPairing] = []
    names_missing = names_index = False
    for entry in index.pairings:
        named = set(entry.paths_in(home))
        names_index = names_index or shard_set.name in named
        if named & missing:
            names_missing = True
        elif named & held:
            naming.append(entry)
    ordered = newest_first(naming)
    # A stable sort: the newest with a note moves to the front, the rest stay.
    first = next((entry for entry in ordered if note_of(entry) is not None), None)
    if first is not None:
        ordered.sort(key=lambda entry: entry is not first)
    all_read = not index.unreadable and not index.newer
    return SetNaming(tuple(ordered), names_missing, names_index, all_read)


def note_of(entry: IndexedPairing) -> str | None:
    """The pairing's note as stored; None when it has none or only whitespace."""
    note = entry.pairing.note
    return note if note is not None and note.strip() else None
