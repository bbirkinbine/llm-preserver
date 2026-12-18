"""The pairing marks ``status`` and ``show`` print (spec 0033 criterion 8).

The pairing cell answers "which of my models could I not run": a model
no pairing references reads ``unpaired``; a paired one shows its latest
pairing's id and state, ``proven`` when any readable test result of it
passed and ``recorded`` otherwise (spec 0035 criteria 11, 12), plus
``last test failed <date>`` when that pairing's latest test result is
not a pass, plus ``closure incomplete`` when that pairing's engine or
dependency pin lacks its submodule closure, plus ``<older id> proven``
when that pairing is not proven but an older pairing of the model is
(the newest such one), so a correction recorded as a new pairing does
not hide a proven route. The id is bare for a
pairing filed under the model itself and ``<owner>/<repo>/<id>`` for
one filed under another model (this one a companion). A model with an unreadable pairing filed under
it reads ``unknown``, and one with a newer-schema pairing ``newer
pairing``: either may be the latest, which this tool cannot tell. A
produced version's row (spec 0037 criterion 8) gets the same cell,
counting only the pairings that use a file of that version.

Reads only; nothing creates ``pairings/``.
"""

from dataclasses import dataclass
from datetime import UTC
from pathlib import Path

from llm_preserver.pairings.index import IndexedPairing, PairingIndex, newest, scan_pairings
from llm_preserver.pairings.result_history import ResultHistory
from llm_preserver.render import clean_text
from llm_preserver.sources.errors import SourceError

UNKNOWN = "unknown"
"""The pairing cell when ``pairings/``, or a pairing filed under the model, cannot be read."""

NEWER = "newer pairing"
"""The pairing cell when a pairing filed under the model has a newer schema."""


def read_pairings(root: Path) -> tuple[PairingIndex | None, str | None]:
    """Scan ``pairings/`` once for a report, closure and test state included.

    Args:
        root: The archive root.

    Returns:
        The index (None when ``pairings/`` cannot be walked: a symlink,
        a permission change, a stale network handle) and a one-line note
        for the human when some or all pairings could not be read (None
        when every pairing was read).
    """
    try:
        index = scan_pairings(root, closure=True, tests=True)
    except (SourceError, OSError) as exc:
        return None, f"note: pairings not read ({exc}); pairing marks are unknown"
    return index, unread_note(index)


def unread_note(index: PairingIndex) -> str | None:
    """A note naming how many pairings could not be read, or None.

    A pairing this tool cannot read may reference any model or source,
    so a mark derived without it says less than it seems to.
    """
    skipped = len(index.unreadable) + len(index.newer)
    if not skipped:
        return None
    return (
        f"note: {skipped} pairing(s) could not be read (unreadable or newer schema);"
        " pairing marks may be incomplete. See `llm-preserver pair list`."
    )


def pairing_cell(index: PairingIndex | None, model_id: str) -> str:
    """The ``pairing`` column for one archived model.

    Args:
        index: The archive's pairings, or None when they could not be read.
        model_id: The model's ``<creator>/<model>`` id.

    Returns:
        ``unpaired``, ``<latest id> proven`` or ``<latest id>
        recorded`` (then ``, last test failed <date>`` when that
        pairing's latest test result is not a pass, then ``, closure
        incomplete`` when its closure is incomplete, then ``, <older id>
        proven`` when it is not proven but an older pairing is),
        ``unknown``, or ``newer pairing``.
    """
    if index is None:
        return UNKNOWN
    return _cell(index, model_id, index.referencing_model(model_id))


def version_pairing_cell(index: PairingIndex | None, produced_id: str, version: int) -> str:
    """The ``pairing`` column for one produced version (spec 0037 criterion 8, decision D2).

    Counts only the pairings that use a file of ``produced_id``'s
    version ``version``, wherever they are filed; the id is bare when a
    pairing is filed under ``produced_id``, ``<filed-under>/<id>``
    otherwise. An unreadable or newer pairing filed under
    ``produced_id`` makes every version row ``unknown`` or ``newer
    pairing``: it may use any version.

    Args:
        index: The archive's pairings, or None when they could not be read.
        produced_id: The ``@NAMESPACE/NAME`` id.
        version: The version's ``N``.

    Returns:
        The same cell forms as :func:`pairing_cell`.
    """
    if index is None:
        return UNKNOWN
    return _cell(index, produced_id, index.referencing_version(produced_id, version))


def _cell(index: PairingIndex, filed_under: str, found: list[IndexedPairing]) -> str:
    """The cell for the pairings ``found`` using a row's files; ``filed_under`` is the row's id."""
    mark = pairing_mark(index, filed_under, found)
    if mark.state == "newer":
        return NEWER
    if mark.latest is None:
        return mark.state
    latest = mark.latest
    cell = f"{clean_text(qualified_id(latest, filed_under), single_line=True)} {mark.state}"
    if latest.tests.latest_failed:
        cell += f", last test failed {latest_test_date(latest.tests)}"
    if latest.closure_incomplete:
        cell += ", closure incomplete"
    if mark.proven is not None and mark.proven is not latest:
        cell += f", {clean_text(qualified_id(mark.proven, filed_under), single_line=True)} proven"
    return cell


@dataclass(frozen=True)
class PairingMark:
    """What a row's pairing cell says, before it is worded.

    Attributes:
        state: ``proven`` or ``recorded`` (the latest pairing's),
            ``unpaired``, ``unknown``, or ``newer``.
        latest: The newest pairing using the row's files; None unless
            ``state`` is its own.
        proven: The newest proven one, ``latest`` itself included.
    """

    state: str
    latest: IndexedPairing | None = None
    proven: IndexedPairing | None = None


def pairing_mark(
    index: PairingIndex | None, filed_under: str, found: list[IndexedPairing]
) -> PairingMark:
    """The mark for the pairings ``found`` using a row's files.

    Args:
        index: The archive's pairings, or None when they could not be read.
        filed_under: The row's model or produced id.
        found: The readable pairings using the row's files.
    """
    if index is None:
        return PairingMark(UNKNOWN)
    proven = newest([entry for entry in found if entry.tests.state == "proven"])
    unread = index.unread_filed_under(filed_under)
    if unread:
        newer = all(entry.newer for entry in unread)
        return PairingMark("newer" if newer else UNKNOWN, proven=proven)
    latest = newest(found)
    if latest is None:
        return PairingMark("unpaired")
    return PairingMark(latest.tests.state, latest, proven)


def latest_test_date(history: ResultHistory) -> str:
    """The latest result's UTC start date, ``YYYY-MM-DD``; empty when there is none."""
    if history.latest is None:
        return ""
    started = history.latest.result.started_at
    if started.tzinfo is not None:
        started = started.astimezone(UTC)
    return started.date().isoformat()


def last_test_line(history: ResultHistory) -> str:
    """``last test: <outcome> <date> (<n> result(s))`` or ``last test: none``.

    ``, <n> unreadable`` is added when some result files could not be
    read; ``<n> results`` counts the readable ones only (spec 0035
    criterion 12).
    """
    if history.latest is None:
        line = "last test: none"
    else:
        outcome = history.latest.result.outcome
        results = count_of(history.count, "result")
        line = f"last test: {outcome} {latest_test_date(history)} ({results})"
    if history.unreadable:
        line += f", {len(history.unreadable)} unreadable"
    return line


def qualified_id(entry: IndexedPairing, model_id: str) -> str:
    """``entry``'s bare id when filed under ``model_id``, else ``<filed-under>/<id>``.

    ``<filed-under>`` is ``<owner>/<repo>``, or ``@NAMESPACE/NAME`` for a
    pairing filed under a produced id.
    """
    if entry.model_id.casefold() == model_id.casefold():
        return entry.id
    return f"{entry.model_id}/{entry.id}"


def count_of(count: int, noun: str) -> str:
    """``1 pin``, ``2 pins``."""
    return f"{count} {noun}" if count == 1 else f"{count} {noun}s"
