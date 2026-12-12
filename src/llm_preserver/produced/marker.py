"""Archive marker 4 for produced versions (spec 0036 criterion 16).

The first ``admit`` raises the marker to 4 with ``min_reader_version``
4, so a tool that does not know ``@`` directories refuses the archive
with "upgrade llm-preserver" instead of reporting them as drift or
crashing. ``--plan`` runs only the check. :func:`as_source_error`
maps a marker refusal to ``admit``'s exit 1, with ``migrate`` in
``next`` for a marker-1 archive.
"""

from collections.abc import Callable
from pathlib import Path

from llm_preserver.archive_marker import (
    LAYOUT_VERSION,
    PRODUCED_MARKER_VERSION,
    ArchiveError,
    ArchiveNeedsMigrationError,
    marker_versions,
    require_archive,
    write_marker,
)
from llm_preserver.envelope import NextCommand
from llm_preserver.sources.errors import SourceArchiveError


def require_produced_layout(root: Path) -> int:
    """Check, writing nothing, that ``root`` may hold produced versions.

    Returns:
        The marker's current ``schema_version``.

    Raises:
        ArchiveNeedsMigrationError: The archive is marker 1 (the old
            ``models/`` layout); ``migrate`` comes first.
        ArchiveError: The write gate refuses the archive.
    """
    require_archive(root)
    current, _ = marker_versions(root)
    if current < LAYOUT_VERSION:
        raise ArchiveNeedsMigrationError(
            f"archive at {root} is schema_version {current} (the old models/ layout); "
            "run 'llm-preserver migrate' on it before admitting produced artifacts"
        )
    return current


def raise_marker_for_produced(root: Path) -> None:
    """Raise the marker to 4 before a produced version appears.

    A marker already at 4 is left byte-for-byte alone.

    Raises:
        ArchiveNeedsMigrationError: The archive is marker 1.
        ArchiveError: The write gate refuses the archive, or the marker
            cannot be written.
    """
    if require_produced_layout(root) >= PRODUCED_MARKER_VERSION:
        return
    write_marker(root, PRODUCED_MARKER_VERSION)


def as_source_error(root: Path, step: Callable[[Path], object]) -> None:
    """Run a marker check or raise, mapping a refusal to ``SourceArchiveError`` (exit 1).

    Raises:
        SourceArchiveError: The step refused the archive; for a
            marker-1 archive, ``migrate`` is in ``next``.
    """
    try:
        step(root)
    except ArchiveNeedsMigrationError as exc:
        migrate = NextCommand(
            argv=["llm-preserver", "migrate", str(root)],
            why="convert the models/ layout so produced artifacts can be admitted",
        )
        raise SourceArchiveError(str(exc), next_steps=[migrate]) from exc
    except ArchiveError as exc:
        raise SourceArchiveError(str(exc)) from exc
