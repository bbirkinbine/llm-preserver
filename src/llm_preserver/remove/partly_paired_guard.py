"""``remove`` stops before deleting a shard a pairing leaves out (spec 0042 criteria 10-12).

A pairing that names only some shards of a set may leave the others out by
mistake or on purpose; the records cannot say which, and a deleted shard
may not be downloadable again. So the removal is refused unless the caller
allows it. After ``pull --replace`` the pairing still pins the old bytes, so
the left-out shard's old copy is guarded too. Files a pairing names are
:mod:`.pairing_guard`'s, which no flag lifts.
"""

from collections.abc import Sequence
from pathlib import Path

from llm_preserver.coverage import shard_sets_of
from llm_preserver.pairings.index import PairingIndex
from llm_preserver.pairings.partly_paired import partly_paired_of
from llm_preserver.records import ModelRecord
from llm_preserver.remove.models import LeftOutShards, PlannedFile, RemoveUserError


class PartlyPairedError(RemoveUserError):
    """A planned file is a shard some pairing leaves out of its set; the CLI exits 2.

    Attributes:
        model_id: The model the removal targets.
        left_out: Each pairing with the planned shards it does not name.
    """

    def __init__(self, model_id: str, left_out: list[LeftOutShards]) -> None:
        """Name the pairings and the shards."""
        self.model_id = model_id
        self.left_out = left_out
        named = "; ".join(
            f"{found.owner} {found.pairing_id} leaves out {', '.join(found.paths)}"
            for found in left_out
        )
        super().__init__(
            f"refusing to remove files of {model_id}: {len(left_out)} pairing(s) use other "
            f"shards of the same set ({named}); pass --allow-partly-paired to remove them anyway"
        )


def shards_left_out(
    model_id: str,
    model_dir: Path | None,
    files: Sequence[PlannedFile],
    record: ModelRecord | None,
    index: PairingIndex,
) -> list[LeftOutShards]:
    """The planned files that are archived shards a pairing leaves out of a set it uses.

    A superseded copy of a left-out shard counts while the pairing pins a
    superseded copy of another shard of the same set: both belong to the
    files the pairing was recorded with.

    Args:
        model_id: The model the removal targets.
        model_dir: Its directory; None when only staging leftovers exist.
        files: The files the plan would delete.
        record: The model's record; None when it is unreadable, and then no
            shard set is known.
        index: The archive's pairings.

    Returns:
        One entry per such pairing, in walk order.
    """
    users = index.referencing_model(model_id)
    if not users or record is None or model_dir is None:
        return []
    planned = {one.path for one in files}
    shard_sets = {one.name: one for one in shard_sets_of(record, model_dir)}
    copies = [entry for one in record.artifacts for entry in one.files if entry.is_superseded]
    found: list[LeftOutShards] = []
    for user in users:
        pins = {pin for home, _, pin in user.file_keys() if home == model_id.casefold()}
        replaced = {copy.superseded_from for copy in copies if (copy.sha256 or "").lower() in pins}
        left_out: list[str] = []
        for partly in partly_paired_of(model_id, user.paths_in(model_id), shard_sets.values()):
            left_out += [path for one in partly.not_named if one.archived for path in one.paths]
            whole = shard_sets[partly.name]
            if replaced & {*whole.missing, *(path for paths in whole.held for path in paths)}:
                unnamed = {path for one in partly.not_named for path in one.paths}
                left_out += [copy.path for copy in copies if copy.superseded_from in unnamed]
        paths = tuple(path for path in dict.fromkeys(left_out) if path in planned)
        if paths:
            found.append(LeftOutShards(user.model_id, user.id, paths))
    return found
