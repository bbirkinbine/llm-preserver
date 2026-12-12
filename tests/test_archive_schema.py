"""Tests for the archive marker's schema version — spec 0017 pass 1.

Retargeted by spec 0031: the marker is now 3 over layout 2, and ``init``
writes ``min_reader_version``. The read/write gate split itself is
pinned in ``test_archive_marker_gates.py``.

Retargeted by spec 0036: the tool now reads and writes marker 4 (the
first ``admit`` raises it), but ``init`` still writes marker 3, byte for
byte as before (criterion 16), because a fresh archive holds no
produced artifacts.

ADR 0003 moves both version numbers: archive ``schema_version`` 1 -> 2,
because a tool that only knows the nested layout must refuse a
converted archive rather than misread it.

Read paths deliberately keep working on a v1 archive: pass 1 only
bumps the number and teaches ``verify`` the ``unmigrated`` verdict.
The content gate that refuses ``pull`` / ``remove`` on a v1 archive
(criteria 23-25) is pass 2 and is not asserted here.
"""

import json
from pathlib import Path

import pytest

from llm_preserver.archive import (
    MARKER_FILENAME,
    SCHEMA_VERSION,
    ArchiveError,
    init_archive,
    require_archive,
)


def write_marker(root: Path, version: int) -> None:
    """Lay down an archive skeleton marked at ``version``."""
    for name in ("models", "runtimes", "manifests"):
        (root / name).mkdir(parents=True, exist_ok=True)
    (root / MARKER_FILENAME).write_text(
        json.dumps({"tool": "llm-preserver", "schema_version": version}),
        encoding="utf-8",
    )


def test_this_tool_writes_and_reads_a_marker_four_archive(tmp_path: Path) -> None:
    # Spec 0036 criterion 16: the first admit raises the marker to 4
    # with min_reader_version 4, so this tool must pass both gates on it.
    from llm_preserver.archive import require_readable_archive

    for name in ("models", "runtimes", "manifests"):
        (tmp_path / name).mkdir()
    (tmp_path / MARKER_FILENAME).write_text(
        json.dumps({"tool": "llm-preserver", "schema_version": 4, "min_reader_version": 4}),
        encoding="utf-8",
    )

    require_archive(tmp_path)  # no raise
    require_readable_archive(tmp_path)  # no raise


def test_init_writes_the_marker_three_bytes_unchanged(tmp_path: Path) -> None:
    # A fresh archive holds nothing a marker-2 reader cannot read (spec
    # 0031 criterion 6a), and spec 0036 criterion 16 keeps these bytes
    # exactly as the marker-3 tool wrote them.
    init_archive(tmp_path)

    assert (tmp_path / MARKER_FILENAME).read_bytes() == (
        b'{\n  "tool": "llm-preserver",\n  "schema_version": 3,\n  "min_reader_version": 2\n}\n'
    )


def test_an_archive_marked_newer_than_this_tool_is_still_refused(tmp_path: Path) -> None:
    # Regression guard for the ADR 0001 rule the bump must not break:
    # this passes today and must keep passing after the bump, which is
    # why it is written against SCHEMA_VERSION rather than a literal.
    write_marker(tmp_path, SCHEMA_VERSION + 1)

    with pytest.raises(ArchiveError):
        require_archive(tmp_path)


def test_a_v1_archive_is_still_readable(tmp_path: Path) -> None:
    # Criterion 23 keeps status / show / verify / views working on an
    # unconverted archive, so the marker check must not refuse v1 —
    # otherwise migrate could never read the archive it exists to fix.
    write_marker(tmp_path, 1)

    require_archive(tmp_path)  # no raise


def test_init_does_not_flip_an_existing_v1_marker(tmp_path: Path) -> None:
    # Criterion 24: the marker flips 1 -> 2 only after a full successful
    # migration, which makes the flip the single durable signal that
    # migration finished. A second `init` over a v1 archive must not
    # forge that signal.
    import json

    from llm_preserver.archive import MARKER_FILENAME, init_archive

    init_archive(tmp_path)
    marker_path = tmp_path / MARKER_FILENAME
    marker_path.write_text(json.dumps({"tool": "llm-preserver", "schema_version": 1}))

    init_archive(tmp_path)

    assert json.loads(marker_path.read_text())["schema_version"] == 1
