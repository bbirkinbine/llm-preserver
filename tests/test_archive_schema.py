"""Tests for the archive marker's schema version — spec 0017 pass 1.

Retargeted by spec 0031: the marker is now 3 over layout 2, and ``init``
writes ``min_reader_version``. The read/write gate split itself is
pinned in ``test_archive_marker_gates.py``.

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


def test_archive_schema_version_is_three_over_layout_two() -> None:
    # Spec 0031 bumps the marker to 3 for sources/ (ADR 0004 rule 12);
    # the models/ layout stays at ADR 0003's 2, the only version
    # migrate may stamp (criterion 6a). Imported from the planned
    # archive_marker module, where the plan moves the marker code.
    from llm_preserver.archive_marker import LAYOUT_VERSION
    from llm_preserver.archive_marker import SCHEMA_VERSION as MARKER_SCHEMA_VERSION

    assert MARKER_SCHEMA_VERSION == 3
    assert SCHEMA_VERSION == MARKER_SCHEMA_VERSION  # still re-exported by archive
    assert LAYOUT_VERSION == 2


def test_init_writes_a_marker_at_the_current_schema(tmp_path: Path) -> None:
    init_archive(tmp_path)

    marker = json.loads((tmp_path / MARKER_FILENAME).read_text(encoding="utf-8"))

    assert marker["schema_version"] == SCHEMA_VERSION
    # A fresh archive holds nothing a marker-2 reader cannot read
    # (spec 0031 criterion 6a).
    assert marker.get("min_reader_version") == 2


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
