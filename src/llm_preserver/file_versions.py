"""Whether this tool may read a versioned archive file (spec 0034 criterion 7).

The archive marker's ``min_reader_version`` rule (spec 0031, see
:func:`llm_preserver.archive_marker.marker_versions`), applied to
``sources.json`` and ``pairing.json``. ``min_reader_version`` is the
oldest schema a reader must understand to use the file correctly;
absent, it equals ``schema_version``.

* ``current``: the file is no newer than the tool, or its
  ``schema_version`` is not an int (validation then reports it invalid).
* ``readable``: newer, but the tool meets ``min_reader_version``; read
  it, ignoring the fields this tool does not know, and never rewrite it.
* ``newer``: anything else newer, including a malformed
  ``min_reader_version`` (not an int, below 1, or above the file's own
  ``schema_version``). Reported as newer, never as corrupt.
"""

from typing import Literal

ReaderVerdict = Literal["current", "readable", "newer"]


def _as_int(value: object) -> int | None:
    """``value`` when it is a plain int (``bool`` excluded), else None."""
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    return None


def reader_verdict(loaded: object, tool_version: int) -> ReaderVerdict:
    """Judge a parsed versioned file against this tool's schema version.

    Args:
        loaded: The file's parsed JSON (any shape).
        tool_version: The schema version this tool reads and writes.

    Returns:
        ``"current"``, ``"readable"`` or ``"newer"`` (see the module
        docstring).
    """
    if not isinstance(loaded, dict):
        return "current"
    schema = _as_int(loaded.get("schema_version"))
    if schema is None or schema <= tool_version:
        return "current"
    min_reader = _as_int(loaded.get("min_reader_version", schema))
    if min_reader is None or min_reader < 1 or min_reader > schema:
        return "newer"
    return "readable" if min_reader <= tool_version else "newer"
