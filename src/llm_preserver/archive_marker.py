"""The archive marker (``archive.json``): versions and the read/write gates.

Split out of ``archive.py`` by spec 0031. The marker carries two
numbers:

- ``schema_version``: the newest archive schema the content uses. A
  tool refuses to *write* (the strict gate, :func:`require_archive`)
  when it is newer than :data:`SCHEMA_VERSION`.
- ``min_reader_version``: the oldest schema a tool must understand to
  *read* the archive safely. A tool refuses to *read*
  (:func:`require_readable_archive`) only when it is newer than
  :data:`SCHEMA_VERSION`. A marker without the field reads as
  ``min_reader_version == schema_version``, which is how every marker
  written before spec 0031 behaves.

Version history: 1 grouped third-party artifacts under the original
model; 2 (spec 0017, ADR 0003) is one directory per source repo, the
``models/`` layout version; 3 (spec 0031) adds ``sources/`` and is
written the first time a command writes there, with
``min_reader_version`` 2 because nothing a marker-2 reader looks at
changes; 4 (spec 0036) adds produced versions under ``models/@NS/NAME/``
and is written by the first ``admit``, with ``min_reader_version`` 4,
because a reader that does not know ``@`` directories would misread
them as hub models.
"""

import json
from pathlib import Path

from llm_preserver.records import MAX_METADATA_BYTES

SCHEMA_VERSION = 4
"""The newest archive schema this tool reads and writes."""

SOURCES_MARKER_VERSION = 3
"""The marker the first write under ``sources/`` raises to (spec 0031);
also what ``init`` writes for a new archive."""

PRODUCED_MARKER_VERSION = 4
"""The marker the first ``admit`` raises to (spec 0036 criterion 16)."""

LAYOUT_VERSION = 2
"""The ``models/`` layout version (ADR 0003): what ``migrate`` converts to.

``migrate`` raises a marker to this and never further, so migrating an
old archive never stamps the ``sources/`` bump."""

SOURCES_MIN_READER_VERSION = 2
"""The ``min_reader_version`` a marker-3 archive carries."""

MIN_READER_VERSIONS: dict[int, int] = {
    SOURCES_MARKER_VERSION: SOURCES_MIN_READER_VERSION,
    PRODUCED_MARKER_VERSION: PRODUCED_MARKER_VERSION,
}
"""The ``min_reader_version`` each marker carries, by ``schema_version``.

Explicit per version, so adding a marker never changes the bytes an
older one is written with. A version not listed (1, 2) is written
without the field, exactly as the tools that introduced it wrote it."""

MARKER_FILENAME = "archive.json"
MARKER_TOOL = "llm-preserver"


class ArchiveError(Exception):
    """A directory cannot be used as (or initialized into) an archive."""


class ArchiveNeedsMigrationError(ArchiveError):
    """The archive's ``models/`` layout predates what the command needs.

    Raised when a write under ``sources/`` meets a marker-1 archive: the
    recovery is ``migrate``, which the caller names as the next step.
    """


def marker_content(version: int) -> dict[str, object]:
    """The marker this tool writes for ``version``.

    Each marker is written exactly as the tool that introduced it wrote
    it (:data:`MIN_READER_VERSIONS`): markers below 3 carry no
    ``min_reader_version``, so an older tool sees the same bytes it
    would have produced.
    """
    content: dict[str, object] = {"tool": MARKER_TOOL, "schema_version": version}
    if version in MIN_READER_VERSIONS:
        content["min_reader_version"] = MIN_READER_VERSIONS[version]
    return content


def write_marker(path: Path, version: int) -> None:
    """Atomically write the marker for ``version`` (tmp file, then rename).

    Raises:
        ArchiveError: If the marker cannot be written.
    """
    try:
        tmp = path / (MARKER_FILENAME + ".tmp")
        tmp.write_text(json.dumps(marker_content(version), indent=2) + "\n", encoding="utf-8")
        tmp.replace(path / MARKER_FILENAME)
    except OSError as exc:
        raise ArchiveError(f"cannot update the archive marker in {path}: {exc}") from exc


def read_marker(path: Path) -> dict[str, object]:
    """Read and minimally validate an ``archive.json`` marker.

    Raises:
        ArchiveError: Symlinked, oversized, unreadable, not an object,
            without an integer ``schema_version``, or with a
            ``min_reader_version`` above its ``schema_version``.
    """
    marker_path = path / MARKER_FILENAME
    if marker_path.is_symlink():
        raise ArchiveError(f"archive marker in {path} is a symlink; refusing to read it")
    try:
        if marker_path.stat().st_size > MAX_METADATA_BYTES:
            raise ArchiveError(f"archive marker in {path} is implausibly large; refusing")
        loaded = json.loads(marker_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ArchiveError(f"unreadable archive marker in {path}: {exc}") from exc
    if not isinstance(loaded, dict):
        raise ArchiveError(f"archive marker in {path} is not a JSON object")
    marker: dict[str, object] = {str(key): value for key, value in loaded.items()}
    if not _is_int(marker.get("schema_version")):
        raise ArchiveError(f"archive marker in {path} has no integer schema_version")
    if "min_reader_version" in marker and not _is_int(marker["min_reader_version"]):
        raise ArchiveError(f"archive marker in {path} has a non-integer min_reader_version")
    schema, min_reader = marker["schema_version"], marker.get("min_reader_version")
    if isinstance(schema, int) and isinstance(min_reader, int) and min_reader > schema:
        raise ArchiveError(
            f"archive marker {marker_path} is malformed: min_reader_version {min_reader} "
            f"is above its schema_version {schema}"
        )
    return marker


def marker_versions(path: Path) -> tuple[int, int]:
    """``(schema_version, min_reader_version)`` from the marker at ``path``.

    A marker without ``min_reader_version`` reads as its own
    ``schema_version`` (criterion 6a).

    Raises:
        ArchiveError: If the marker is unreadable or malformed.
    """
    marker = read_marker(path)
    schema = marker["schema_version"]
    min_reader = marker.get("min_reader_version", schema)
    if not isinstance(schema, int) or not isinstance(min_reader, int):  # pragma: no cover
        raise ArchiveError(f"archive marker in {path} has non-integer versions")
    return schema, min_reader


def is_archive(path: Path) -> bool:
    """Return True if ``path`` carries an ``archive.json`` marker."""
    return (path / MARKER_FILENAME).is_file()


def require_archive(path: Path) -> None:
    """The write gate: ``path`` is an archive this tool may write to.

    Every command that writes (``pull``, ``remove``, ``migrate``,
    ``discover``, ``init`` on an existing archive, and ``sources add`` /
    ``sync`` / ``pin``) calls this. A new caller that picks it by
    default fails closed.

    Raises:
        ArchiveError: If there is no valid marker, or its
            ``schema_version`` is newer than this tool understands.
    """
    _require_marker(path)
    schema, _ = marker_versions(path)
    if schema > SCHEMA_VERSION:
        raise ArchiveError(
            f"archive at {path} has schema_version {schema}; this tool writes archives "
            f"up to schema {SCHEMA_VERSION} — upgrade llm-preserver"
        )


def require_readable_archive(path: Path) -> None:
    """The read gate: ``path`` is an archive this tool may read.

    Read-only commands (``status``, ``show``, ``verify``, ``views``,
    ``sources list``) call this. It refuses only when the marker's
    ``min_reader_version`` is newer than this tool.

    Raises:
        ArchiveError: If there is no valid marker, or it needs a newer
            reader than this tool.
    """
    _require_marker(path)
    _, min_reader = marker_versions(path)
    if min_reader > SCHEMA_VERSION:
        raise ArchiveError(
            f"archive at {path} needs a reader of schema {min_reader}; this tool reads "
            f"up to schema {SCHEMA_VERSION} — upgrade llm-preserver"
        )


def set_schema_version(path: Path, version: int) -> None:
    """Raise the archive marker to ``version``; never lower it.

    Used by ``migrate`` at the end of a full conversion (with
    :data:`LAYOUT_VERSION`). A marker already at or past ``version`` is
    left byte-for-byte alone, so migrating a marker-3 archive keeps it
    at 3 (criterion 6a).

    Raises:
        ArchiveError: If the marker cannot be read or replaced.
    """
    current, _ = marker_versions(path)
    if current >= version:
        return
    write_marker(path, version)


def raise_marker_for_sources(root: Path) -> None:
    """Raise the marker to 3 before the first write under ``sources/``.

    Called by every ``sources`` write, never by a ``--plan``. Writes
    ``{schema_version: 3, min_reader_version: 2}``; a marker already at
    3 or above (a produced archive, marker 4) is left alone.

    Raises:
        ArchiveNeedsMigrationError: The archive is marker 1: its
            ``models/`` layout must be migrated first.
        ArchiveError: The write gate refuses the archive, or the marker
            cannot be written.
    """
    current = require_sources_layout(root)
    if current >= SOURCES_MARKER_VERSION:
        return
    write_marker(root, SOURCES_MARKER_VERSION)


def require_sources_layout(root: Path) -> int:
    """Check, writing nothing, that ``root`` may hold ``sources/``.

    The check half of :func:`raise_marker_for_sources`, which a
    ``--plan`` runs so it never predicts a write the real run refuses.

    Returns:
        The marker's current ``schema_version``.

    Raises:
        ArchiveNeedsMigrationError: The archive is marker 1.
        ArchiveError: The write gate refuses the archive.
    """
    require_archive(root)
    current, _ = marker_versions(root)
    if current < LAYOUT_VERSION:
        raise ArchiveNeedsMigrationError(
            f"archive at {root} is schema_version {current} (the old models/ layout); "
            "run 'llm-preserver migrate' on it before adding sources"
        )
    return current


def _require_marker(path: Path) -> None:
    if not is_archive(path):
        raise ArchiveError(f"{path} is not an llm-preserver archive (no {MARKER_FILENAME})")


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)
