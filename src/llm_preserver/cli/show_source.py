"""``show URL``: one declared engine source, its pins, and who uses each (spec 0033 8a).

The URL is parsed through the same policy seam the ``sources`` commands
read (``cli.sources_cmd.URL_POLICY``), so a URL ``sources add`` would
refuse is refused here too. A URL that parses but is not in
``sources.json`` exits 1 naming it as not declared. Under each pin are
the pairings that use that commit, as their engine or as a dependency,
each with its state word, ``proven`` or ``recorded`` (spec 0035
criterion 12; no test line here); a pairing on a commit with no pin
record is listed after the pins, so nothing using the source is hidden.
When ``pairings/`` cannot be read, each pin says ``pairings unknown``
rather than ``unpaired``. The size
reads ``missing`` when the bare repo is gone or unreadable, as in
``status``. A recorded sync failure prints ``last sync failed: <date>:
<error>`` after ``last synced:`` whenever it is set (spec 0034
criterion 3). Reads only, through the lenient ``sources.json`` reader;
never writes.
"""

from pathlib import Path

import typer

from llm_preserver.cli.pairing_marks import read_pairings
from llm_preserver.cli.read_result import ReadStop
from llm_preserver.cli.sources_cmd.output import current_policy
from llm_preserver.cli.status_sources import size_cell
from llm_preserver.envelope import NextCommand
from llm_preserver.pairings.closure import entry_for, same_source
from llm_preserver.pairings.index import IndexedPairing, PairingIndex
from llm_preserver.render import clean_text
from llm_preserver.sources.errors import SourceError
from llm_preserver.sources.listing import listed_source
from llm_preserver.sources.models import SourceEntry, SourcePin
from llm_preserver.sources.store import read_sources
from llm_preserver.sources.urls import parse_source_url


def looks_like_url(target: str) -> bool:
    """True when ``show``'s argument is a source URL rather than a model id."""
    return "://" in target


def show_source(root: Path, target: str) -> None:
    """Print one declared source's pins and the pairings using each.

    Args:
        root: The archive root (already through the read gate).
        target: The source URL as given.

    Raises:
        ReadStop: As :func:`find_declared`.
    """
    entry = find_declared(root, target)
    index, note = read_pairings(root)
    for line in _source_lines(entry, index, _size(root, entry)):
        typer.echo(clean_text(line, single_line=True))
    if note:
        typer.echo(note)


def find_declared(root: Path, target: str) -> SourceEntry:
    """The ``sources.json`` entry ``target`` names.

    Args:
        root: The archive root.
        target: The source URL as given.

    Raises:
        ReadStop: Exit 1 when the URL is refused, ``sources.json``
            cannot be read, or the URL is not declared.
    """
    try:
        parsed = parse_source_url(target, current_policy())
        declared = read_sources(root)
    except (SourceError, OSError) as exc:
        raise ReadStop(str(exc)) from exc
    entry = entry_for(declared, parsed.url)
    if entry is None:
        add = NextCommand(
            ["llm-preserver", "sources", "add", parsed.url, str(root.absolute())],
            "declare this source and fetch it",
        )
        raise ReadStop(
            f"{parsed.url} is not declared in {root}; declare it with"
            f" `llm-preserver sources add {parsed.url}`",
            next_steps=[add],
        )
    return entry


def _size(root: Path, entry: SourceEntry) -> str:
    """The ``size:`` value: a size, ``missing``, or ``unknown`` with why."""
    try:
        return size_cell(listed_source(root.absolute(), entry))
    except (SourceError, OSError) as exc:
        return f"unknown ({exc})"


def _source_lines(entry: SourceEntry, index: PairingIndex | None, size: str) -> list[str]:
    synced = entry.last_synced_at
    no_users = "    unpaired" if index is not None else "    pairings unknown"
    lines = [
        f"source: {entry.url}",
        f"path: {entry.path}",
        f"size: {size}",
        f"added: {entry.added_at.date().isoformat()}",
        f"last synced: {synced.date().isoformat() if synced else 'never'}",
    ]
    failure = entry.last_sync_failure
    if failure is not None:
        lines.append(f"last sync failed: {failure.at.date().isoformat()}: {failure.error}")
    lines.append(f"pins: {len(entry.pins)}")
    uses = _uses(index, entry.url)
    for pin in entry.pins:
        lines.append(_pin_head(pin))
        on_pin = [(found, kind) for found, kind, sha in uses if sha == pin.sha]
        lines += [_pairing_line(found, kind) for found, kind in on_pin] or [no_users]
    pinned = {pin.sha for pin in entry.pins}
    unpinned = [use for use in uses if use[2] not in pinned]
    if unpinned:
        lines.append("pairings on commits with no pin record:")
        for found, kind, sha in unpinned:
            lines += [f"- {sha}", _pairing_line(found, kind)]
    return lines


def _pin_head(pin: SourcePin) -> str:
    head = f"- {pin.sha}  pinned {pin.pinned_at.date().isoformat()}"
    if pin.submodules:
        head += f"  {len(pin.submodules)} submodule link(s)"
    if pin.unresolved:
        head += f"  {len(pin.unresolved)} unresolved"
    return head


def uses_by_commit(index: PairingIndex, url: str) -> dict[str, list[tuple[IndexedPairing, str]]]:
    """Each commit of ``url`` a pairing uses, with ``(pairing, engine|dependency)`` per use."""
    found: dict[str, list[tuple[IndexedPairing, str]]] = {}
    for user, kind, sha in _uses(index, url):
        found.setdefault(sha, []).append((user, kind))
    return found


def _uses(index: PairingIndex | None, url: str) -> list[tuple[IndexedPairing, str, str]]:
    """Each ``(pairing, engine|dependency, sha)`` that uses ``url``; none without an index."""
    found: list[tuple[IndexedPairing, str, str]] = []
    for user in [] if index is None else index.using_source(url):
        pairing = user.pairing
        if same_source(pairing.engine.target, url):
            found.append((user, "engine", pairing.engine.pin))
        found += [
            (user, "dependency", ref.pin) for ref in pairing.depends if same_source(ref.target, url)
        ]
    return found


def _pairing_line(found: IndexedPairing, kind: str) -> str:
    state = found.tests.state
    if found.closure_incomplete:
        state += ", closure incomplete"
    return f"    {found.model_id}/{found.id}  {kind}  {state}"
