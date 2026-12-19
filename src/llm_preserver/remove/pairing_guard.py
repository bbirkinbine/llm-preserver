"""``remove`` respects pairings (spec 0033 criterion 9).

A planned file is referenced when any pairing names it by (model, path)
or pins it by (model, SHA-256), so the superseded copy a
``pull --replace`` moved aside (spec 0027) stays protected by its bytes
and the replaced path by its name. A referenced file refuses the whole
removal: nothing is deleted in that run, and there is no ``--force``
(a referenced file stays until a later spec adds pairing retirement).

A ``pairing.json`` this tool cannot read, or one newer than it, fails
the removal closed: the tool cannot prove the file is unreferenced.

A produced version (``remove @NAMESPACE/NAME --version N``) is guarded
the same way (spec 0037 criterion 10): any pairing that uses a file of
version N refuses it, whether filed under the ``@`` id or under a hub
model that pairs the file as a companion.
"""

from collections.abc import Sequence
from pathlib import Path

from llm_preserver.pairings.index import PairingIndex, scan_pairings
from llm_preserver.pairings.inputs import recorded_sha256s
from llm_preserver.records import ModelRecord
from llm_preserver.remove.models import PlannedFile, RemoveError, RemoveUserError
from llm_preserver.sources.errors import SourceArchiveError


class PairedFilesError(RemoveUserError):
    """A planned file is referenced by a pairing; the CLI exits 2.

    Attributes:
        model_id: The model the removal targets.
        pairings: The sorted ``(model_id, pairing_id)`` of every pairing
            referencing a planned file.
    """

    def __init__(self, model_id: str, pairings: list[tuple[str, str]]) -> None:
        self.model_id = model_id
        self.pairings = pairings
        named = ", ".join(f"{owner_repo} {pairing_id}" for owner_repo, pairing_id in pairings)
        super().__init__(
            f"refusing to remove files of {model_id}: {len(pairings)} pairing(s) reference "
            f"them ({named}); nothing was removed. A paired file cannot be removed "
            "until pairing retirement exists; remove only files no pairing names"
        )


class PairedVersionError(RemoveUserError):
    """A pairing uses a file of the produced version; the CLI exits 2.

    Attributes:
        produced_id: The ``@NAMESPACE/NAME`` id.
        version: The version ``N`` the removal targets.
        pairings: The sorted ``(model_id, pairing_id)`` of every pairing
            using a file of the version, with the home it is filed under.
    """

    def __init__(self, produced_id: str, version: int, pairings: list[tuple[str, str]]) -> None:
        self.produced_id = produced_id
        self.version = version
        self.pairings = pairings
        named = ", ".join(f"{home} {pairing_id}" for home, pairing_id in pairings)
        super().__init__(
            f"refusing to remove {produced_id} v{version}: {len(pairings)} pairing(s) use "
            f"its files ({named}); nothing was removed. A paired version cannot be removed "
            "until pairing retirement exists (see 'pair list')"
        )


def refuse_paired_files(
    root: Path,
    model_id: str,
    files: Sequence[PlannedFile],
    record: ModelRecord | None,
) -> PairingIndex:
    """Refuse a removal that would delete a file any pairing references.

    Args:
        root: The archive root.
        model_id: The model the removal targets.
        files: The files the plan would delete.
        record: The model's record, for each planned file's SHA-256;
            None when it is unreadable (paths are still matched).

    Returns:
        The pairings as read, all of them readable; empty, and not read,
        when ``files`` is.

    Raises:
        PairedFilesError: A pairing references a planned file (exit 2).
        RemoveError: ``pairings/`` is a symlink, or a pairing cannot be
            read or is newer than this tool, so no file can be proven
            unreferenced (exit 1).
    """
    if not files:
        return PairingIndex()
    try:
        index = scan_pairings(root)  # files only: closure state is not needed here
    except SourceArchiveError as exc:
        raise RemoveError(f"cannot check pairings before removing: {exc}") from exc
    hashes = {} if record is None else recorded_sha256s(record)
    referencing: set[tuple[str, str]] = set()
    for planned in files:
        found = index.referencing_path(model_id, planned.path)
        sha256 = hashes.get(planned.path)
        if sha256 is not None:
            found += index.referencing_sha256(model_id, sha256)
        referencing |= {(entry.model_id, entry.id) for entry in found}
    if referencing:
        raise PairedFilesError(model_id, sorted(referencing))
    _fail_closed(index)
    return index


def refuse_paired_version(root: Path, produced_id: str, version: int) -> None:
    """Refuse removing a produced version while any pairing uses one of its files.

    Args:
        root: The archive root.
        produced_id: The ``@NAMESPACE/NAME`` id, as parsed and printed.
        version: The version ``N`` to remove.

    Raises:
        PairedVersionError: A pairing uses a file of the version (exit 2).
        RemoveError: ``pairings/`` is a symlink, or a pairing cannot be
            read or is newer than this tool, so the version cannot be
            proven unreferenced (exit 1).
    """
    try:
        index = scan_pairings(root)  # files only: closure state is not needed here
    except SourceArchiveError as exc:
        raise RemoveError(f"cannot check pairings before removing: {exc}") from exc
    found = index.referencing_version(produced_id, version)
    if found:
        raise PairedVersionError(
            produced_id, version, sorted({(entry.model_id, entry.id) for entry in found})
        )
    _fail_closed(index)


def _fail_closed(index: PairingIndex) -> None:
    """Refuse when any pairing could not be read (exit 1), naming each."""
    blocked = [*index.unreadable, *index.newer]
    if not blocked:
        return
    named = "; ".join(f"{entry.model_id} {entry.id}: {entry.error}" for entry in blocked)
    raise RemoveError(
        f"refusing to remove: {len(blocked)} pairing(s) cannot be read by this tool, so "
        f"no file can be proven unreferenced ({named}); nothing was removed"
    )
