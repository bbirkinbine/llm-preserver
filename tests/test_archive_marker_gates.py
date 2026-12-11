"""The archive marker's read and write gates (spec 0031 criteria 6, 6a).

Marker 3 adds ``min_reader_version``: the oldest schema a tool must
understand to *read* the archive. The write gate (``require_archive``)
stays strict on ``schema_version``; the new read gate
(``require_readable_archive``) refuses only when ``min_reader_version``
is newer than this tool. A marker without the field reads as
``min_reader_version == schema_version`` (today's behavior).

``raise_marker_for_sources`` is the one place marker 3 is written for an
existing archive: before the first write under ``sources/``. Its
``--plan`` half ("never on plan") is pinned where plan lives, in
``test_sources_add.py``; migrate's "never lowers" in
``test_migrate_marker.py``, which drives it through a real migration.
A ``min_reader_version`` above ``schema_version`` is a malformed marker
that both gates refuse.

Expected red (test-first): ``llm_preserver.archive_marker`` does not
exist yet (ModuleNotFoundError naming the planned module).
"""

from pathlib import Path

import pytest
from sources_shapes import new_archive, read_marker

from llm_preserver.archive import ArchiveError


def newer() -> int:
    """A schema_version one past what this tool writes."""
    from llm_preserver.archive_marker import SCHEMA_VERSION

    return SCHEMA_VERSION + 1


def test_read_gate_admits_a_newer_archive_that_keeps_min_reader_low(tmp_path: Path) -> None:
    from llm_preserver.archive_marker import require_readable_archive

    root = new_archive(
        tmp_path,
        {"tool": "llm-preserver", "schema_version": newer(), "min_reader_version": 2},
    )

    require_readable_archive(root)  # no raise


def test_write_gate_refuses_the_same_newer_archive(tmp_path: Path) -> None:
    from llm_preserver.archive_marker import require_archive

    root = new_archive(
        tmp_path,
        {"tool": "llm-preserver", "schema_version": newer(), "min_reader_version": 2},
    )

    with pytest.raises(ArchiveError, match="upgrade"):
        require_archive(root)


def test_a_marker_without_min_reader_reads_as_its_own_schema_version(tmp_path: Path) -> None:
    # Today's behavior for every marker written before 0031: a newer
    # marker with no min_reader_version is refused for reading too.
    from llm_preserver.archive_marker import require_readable_archive

    root = new_archive(tmp_path, {"tool": "llm-preserver", "schema_version": newer()})

    with pytest.raises(ArchiveError, match="upgrade"):
        require_readable_archive(root)


def test_read_gate_refuses_a_min_reader_newer_than_this_tool(tmp_path: Path) -> None:
    from llm_preserver.archive_marker import require_readable_archive

    root = new_archive(
        tmp_path,
        {"tool": "llm-preserver", "schema_version": newer(), "min_reader_version": newer()},
    )

    with pytest.raises(ArchiveError, match="upgrade"):
        require_readable_archive(root)


@pytest.mark.parametrize("version", [1, 2, 3])
def test_read_gate_admits_every_marker_this_tool_knows(tmp_path: Path, version: int) -> None:
    from llm_preserver.archive_marker import require_readable_archive

    root = new_archive(tmp_path, {"tool": "llm-preserver", "schema_version": version})

    require_readable_archive(root)  # no raise


def test_first_sources_write_raises_marker_two_to_three_with_min_reader_two(
    tmp_path: Path,
) -> None:
    from llm_preserver.archive_marker import raise_marker_for_sources

    root = new_archive(tmp_path, {"tool": "llm-preserver", "schema_version": 2})

    raise_marker_for_sources(root)

    marker = read_marker(root)
    assert marker["schema_version"] == 3
    # Nothing a marker-2 reader looks at changes, so a marker-2 reader
    # may still read (criterion 6a).
    assert marker["min_reader_version"] == 2
    assert marker["tool"] == "llm-preserver"


def test_raising_an_already_raised_marker_changes_nothing(tmp_path: Path) -> None:
    from llm_preserver.archive_marker import raise_marker_for_sources

    root = new_archive(tmp_path, {"tool": "llm-preserver", "schema_version": 2})
    raise_marker_for_sources(root)
    before = (root / "archive.json").read_bytes()

    raise_marker_for_sources(root)

    assert (root / "archive.json").read_bytes() == before


def test_a_marker_one_archive_is_refused_and_names_migrate(tmp_path: Path) -> None:
    # Writing sources/ into an unconverted archive would stamp marker 3
    # over a v1 models/ layout; the refusal points at migrate instead
    # (the CLI test pins `migrate` in the envelope's `next`).
    from llm_preserver.archive_marker import raise_marker_for_sources

    root = new_archive(tmp_path, {"tool": "llm-preserver", "schema_version": 1})

    with pytest.raises(ArchiveError, match="migrate"):
        raise_marker_for_sources(root)

    assert read_marker(root)["schema_version"] == 1
    assert not (root / "sources").exists()


@pytest.mark.parametrize("gate", ["require_archive", "require_readable_archive"])
def test_a_min_reader_above_the_schema_version_is_a_malformed_marker(
    tmp_path: Path, gate: str
) -> None:
    # min_reader_version is "the oldest schema a reader must know"; one
    # past the archive's own schema is nonsense, and the write gate,
    # which looks only at schema_version, must not admit it.
    from llm_preserver import archive_marker

    root = new_archive(
        tmp_path, {"tool": "llm-preserver", "schema_version": 3, "min_reader_version": 9}
    )

    with pytest.raises(ArchiveError, match=r"archive\.json"):
        getattr(archive_marker, gate)(root)
