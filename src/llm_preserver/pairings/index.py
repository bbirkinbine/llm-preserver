"""Reverse links from models and sources to pairings (spec 0033 criteria 8, 9, 12).

Reverse links are never stored (ADR 0004 rule 12): :func:`scan_pairings`
reads every ``pairing.json`` under ``pairings/`` once and answers every
"which pairings ..." question from that one scan. ``status``, ``show``,
``pair list``, ``remove`` and ``verify`` all read pairings through it.
Only ``status``, ``show`` and ``pair list`` ask it to read each
pairing's ``tests/`` as well (spec 0035 criterion 11).

A pairing this tool cannot read (not a valid file, or one that needs a
newer reader: spec 0034 criterion 7) is listed apart in ``unreadable``
or ``newer``,
never in ``pairings``, and never stops the scan: a caller that must
prove a file unreferenced (``remove``) fails closed on either list.

Model ids are compared ignoring case (the archive may sit on a
case-insensitive filesystem, and ``pair add`` refuses a second spelling);
paths inside a model are compared exactly.
"""

import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from llm_preserver.references import split_model_file_target
from llm_preserver.sources.errors import SourceArchiveError
from llm_preserver.sources.models import SourcesFile
from llm_preserver.sources.store import read_sources

from .closure import closure_incomplete, same_source
from .models import PairingFile, PairingNewerError, PairingReadError, load_pairing
from .paths import iter_pairing_dirs
from .result_history import EMPTY_HISTORY, ResultHistory, read_history

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class IndexedPairing:
    """One readable pairing.

    Attributes:
        model_id: The model id it is filed under (``pairings/<owner>/<repo>``).
        id: Its directory name, ``<YYYY-MM-DD>-<engine>[-N]``.
        path: Its directory.
        pairing: The parsed ``pairing.json``.
        closure_incomplete: True when an engine or dependency pin lacks
            its complete submodule closure in ``sources.json``; None
            when it was not asked for (``scan_pairings(closure=False)``)
            or ``sources.json`` could not be read, so it is not known.
        tests: Its derived test state; the empty history when it was
            not asked for (``scan_pairings(tests=False)``).
    """

    model_id: str
    id: str
    path: Path
    pairing: PairingFile
    closure_incomplete: bool | None
    tests: ResultHistory = EMPTY_HISTORY

    def file_keys(self) -> list[tuple[str, str, str]]:
        """``(model_id casefolded, path, sha256)`` for every referenced file."""
        keys = []
        for paired in self.pairing.files:
            model_id, path = split_model_file_target(paired.ref.target)
            keys.append((model_id.casefold(), path, paired.ref.pin))
        return keys


@dataclass(frozen=True)
class UnreadablePairing:
    """A pairing directory whose ``pairing.json`` this tool cannot read.

    Attributes:
        model_id: The model id it is filed under.
        id: Its directory name.
        path: Its directory.
        error: Why it could not be read.
        newer: True when it needs a newer reader than this tool.
    """

    model_id: str
    id: str
    path: Path
    error: str
    newer: bool


@dataclass
class PairingIndex:
    """Every pairing in an archive, scanned once.

    Attributes:
        pairings: The readable pairings, in walk order.
        unreadable: Pairings whose ``pairing.json`` is not a valid file.
        newer: Pairings that need a newer reader than this tool.
        scanned: Every pairing directory, readable or not, in walk order
            (by owner, repo, then directory name).
    """

    pairings: list[IndexedPairing] = field(default_factory=list)
    unreadable: list[UnreadablePairing] = field(default_factory=list)
    newer: list[UnreadablePairing] = field(default_factory=list)
    scanned: list[IndexedPairing | UnreadablePairing] = field(default_factory=list)

    def keyed_by(self, model_id: str) -> list[IndexedPairing]:
        """The readable pairings filed under ``model_id``."""
        wanted = model_id.casefold()
        return [entry for entry in self.pairings if entry.model_id.casefold() == wanted]

    def referencing_model(self, model_id: str) -> list[IndexedPairing]:
        """The readable pairings naming any file of ``model_id``, companions included."""
        wanted = model_id.casefold()
        return [
            entry for entry in self.pairings if any(key[0] == wanted for key in entry.file_keys())
        ]

    def referencing_path(self, model_id: str, path: str) -> list[IndexedPairing]:
        """The readable pairings naming ``path`` inside ``model_id``."""
        wanted = model_id.casefold()
        return [
            entry
            for entry in self.pairings
            if any(key[:2] == (wanted, path) for key in entry.file_keys())
        ]

    def referencing_sha256(self, model_id: str, sha256: str) -> list[IndexedPairing]:
        """The readable pairings pinning a file of ``model_id`` by ``sha256``."""
        wanted = (model_id.casefold(), sha256.lower())
        return [
            entry
            for entry in self.pairings
            if any((key[0], key[2]) == wanted for key in entry.file_keys())
        ]

    def using_source(self, url: str) -> list[IndexedPairing]:
        """The readable pairings using ``url`` as their engine or a dependency."""
        return [
            entry
            for entry in self.pairings
            if any(
                same_source(ref.target, url)
                for ref in [entry.pairing.engine, *entry.pairing.depends]
            )
        ]

    def unread_filed_under(self, model_id: str) -> list[UnreadablePairing]:
        """The unreadable and newer pairings filed under ``model_id``, in walk order.

        Either may be the model's latest pairing, which this tool then
        cannot name.
        """
        wanted = model_id.casefold()
        return [
            entry
            for entry in self.scanned
            if isinstance(entry, UnreadablePairing) and entry.model_id.casefold() == wanted
        ]

    def latest(self, model_id: str) -> IndexedPairing | None:
        """The newest pairing referencing ``model_id`` by ``created_at``; None when unpaired."""
        found = self.referencing_model(model_id)
        if not found:
            return None
        return max(found, key=_newest_first)

    def latest_proven(self, model_id: str) -> IndexedPairing | None:
        """The newest ``proven`` pairing referencing ``model_id`` (ordered as in :meth:`latest`).

        None when no pairing of the model has a passing result (or
        ``tests`` were not scanned).
        """
        proven = [e for e in self.referencing_model(model_id) if e.tests.state == "proven"]
        return max(proven, key=_newest_first) if proven else None


def _newest_first(entry: IndexedPairing) -> tuple[datetime, str]:
    """The order "newest pairing": ``created_at`` (UTC), then id."""
    return (_as_utc(entry.pairing.created_at), entry.id)


def scan_pairings(root: Path, *, closure: bool = False, tests: bool = False) -> PairingIndex:
    """Read every pairing under ``root``'s ``pairings/``; never writes.

    Args:
        root: The archive root. An archive without ``pairings/`` has an
            empty index.
        closure: Also derive each pairing's ``closure_incomplete`` from
            ``sources.json`` (``verify``, ``pair list``, ``status``).
            Off by default: ``remove``'s guard needs only the files, so
            it never reads ``sources.json``.
        tests: Also read each readable pairing's ``tests/`` into
            ``IndexedPairing.tests`` (``status``, ``show``, ``pair
            list``). Off by default: ``remove`` and ``verify`` keep the
            cheap scan.

    Returns:
        The index. ``closure_incomplete`` is None on every pairing when
        ``closure`` is off or ``sources.json`` cannot be read (then
        logged at debug; ``verify`` reports it itself).

    Raises:
        SourceArchiveError: ``pairings/`` is a symlink (exit 1).
    """
    index = PairingIndex()
    found = iter_pairing_dirs(root)
    if not found:
        return index
    declared = _declared_sources(root) if closure else None
    for model_id, directory in found:
        entry = _read(model_id, directory, declared, tests=tests)
        index.scanned.append(entry)
        if isinstance(entry, IndexedPairing):
            index.pairings.append(entry)
        elif entry.newer:
            index.newer.append(entry)
        else:
            index.unreadable.append(entry)
    return index


def _read(
    model_id: str, directory: Path, declared: SourcesFile | None, *, tests: bool
) -> IndexedPairing | UnreadablePairing:
    try:
        pairing = load_pairing(directory)
    except PairingNewerError as exc:
        return UnreadablePairing(model_id, directory.name, directory, str(exc), newer=True)
    except PairingReadError as exc:
        return UnreadablePairing(model_id, directory.name, directory, str(exc), newer=False)
    incomplete = (
        None
        if declared is None
        else closure_incomplete(declared, [pairing.engine, *pairing.depends])
    )
    history = read_history(directory) if tests else EMPTY_HISTORY
    return IndexedPairing(model_id, directory.name, directory, pairing, incomplete, history)


def _declared_sources(root: Path) -> SourcesFile | None:
    """``sources.json``, or None when it cannot be read (closure then unknown).

    An ``OSError`` (a mode-0 ``sources/``, a stale network handle) is
    the same unknown: the pairings themselves can still be read.
    """
    try:
        return read_sources(root)
    except (SourceArchiveError, OSError) as exc:
        logger.debug("closure state of pairings unknown: %s", exc)
        return None


def _as_utc(moment: datetime) -> datetime:
    """``moment`` made comparable: a naive time is read as UTC."""
    return moment if moment.tzinfo is not None else moment.replace(tzinfo=UTC)
