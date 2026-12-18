"""``status``'s engine-sources section (spec 0033 criterion 8a).

It answers "which engines am I keeping that nothing needs": one line per
declared source with its size (``missing`` when the bare repo is gone or unreadable), last sync
date (or ``never``; ``sync failed <date>`` when a recorded sync failure
is newer than the last success, spec 0034 criterion 3), pin count, and how many pairings use it
(``unpaired`` when none). It is printed only when the archive has
``sources/``; a ``sources/`` or ``sources.json`` this tool cannot read
becomes one error line in the section, never a failed ``status``.

Everything here reads; nothing creates ``sources/``.
"""

import os
from pathlib import Path

from llm_preserver.cli.pairing_marks import UNKNOWN, count_of
from llm_preserver.pairings.index import PairingIndex
from llm_preserver.pull_preflight import human_size
from llm_preserver.render import clean_text
from llm_preserver.sources.errors import SourceError
from llm_preserver.sources.listing import ListedSource, list_sources
from llm_preserver.sources.store import sources_root

MISSING = "missing"
"""The size cell of a declared source whose bare repo is gone or unreadable."""


def size_cell(source: ListedSource) -> str:
    """``source``'s size, or ``missing`` when its bare repo is gone or unreadable.

    ``sources list`` reports such a repo as 0 bytes; a ``0 B`` cell would
    read as an empty repo that is still kept.
    """
    if is_missing(Path(source.path)):
        return MISSING
    return human_size(source.size_bytes)


def is_missing(path: Path) -> bool:
    """True when the bare repo at ``path`` is gone, a symlink, or cannot be listed."""
    try:
        if path.is_symlink() or not path.is_dir():
            return True
        with os.scandir(path) as entries:
            next(entries, None)
    except OSError:
        return True
    return False


def engine_section(root: Path, index: PairingIndex | None) -> list[str]:
    """The engine-sources lines ``status`` prints after the model table.

    Args:
        root: The archive root.
        index: The archive's pairings (None when they could not be read).

    Returns:
        No lines when the archive has no ``sources/``; otherwise a
        heading and one aligned line per declared source, or one error
        line when the sources cannot be listed.
    """
    if not os.path.lexists(sources_root(root)):
        return []
    try:
        listed = list_sources(root).sources
    except (SourceError, OSError) as exc:
        return ["engine sources:", f"  error: cannot list engine sources: {exc}"]
    if not listed:
        return ["engine sources: none declared"]
    rows = [_source_row(source, index) for source in listed]
    widths = [max(len(row[i]) for row in rows) for i in range(len(rows[0]))]
    lines = ["engine sources:"]
    for row in rows:
        cells = (cell.ljust(width) for cell, width in zip(row, widths, strict=True))
        lines.append(("  " + "  ".join(cells)).rstrip())
    return lines


def _source_row(source: ListedSource, index: PairingIndex | None) -> tuple[str, ...]:
    return (
        clean_text(source.url, single_line=True),
        size_cell(source),
        _sync_cell(source),
        count_of(len(source.pins), "pin"),
        _pairings_cell(source.url, index),
    )


def _sync_cell(source: ListedSource) -> str:
    """``sync failed <date>`` when the last sync failed, else ``synced <date>``."""
    if source.sync_failed_at is not None:
        return f"sync failed {source.sync_failed_at[:10]}"
    synced = source.last_synced_at
    return f"synced {synced[:10]}" if synced else "never synced"


def _pairings_cell(url: str, index: PairingIndex | None) -> str:
    if index is None:
        return f"pairings {UNKNOWN}"
    using = len(index.using_source(url))
    return count_of(using, "pairing") if using else "unpaired"
