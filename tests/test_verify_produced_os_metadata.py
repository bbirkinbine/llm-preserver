"""OS metadata files under ``@`` are notes, not drift (spec 0036 criterion 18).

Finder and Explorer drop ``.DS_Store``, ``Thumbs.db`` and ``._<name>``
AppleDouble files into any directory a person browses, a network share
included. Inside a version (at any depth) and loose under
``models/@NAMESPACE/`` or ``models/@NAMESPACE/NAME/``, ``verify`` names
each on a ``note:`` line and leaves the exit code alone; any other
unexpected file is still drift (exit 5). Removing a version removes its
metadata files with it, and an identical re-admission still matches.

Output is ``click.unstyle``d; nothing here counts lines through a
stderr merge.

Expected red (review round 2): each metadata file is reported as
unrecorded or stray drift at exit 5 (behavior-level AssertionError).
"""

from pathlib import Path

import click
import pytest
from pairing_shapes import Shelf
from produced_shapes import (
    PRODUCED_ID,
    admit,
    admit_request,
    admit_version,
    make_output,
    produced_home,
    produced_shelf,
    version_path,
)
from typer.testing import CliRunner, Result

from llm_preserver.cli import app

runner = CliRunner()
METADATA_NAMES = [".DS_Store", "Thumbs.db", "._tiny-chat-mine-Q4_K_M.gguf"]
PLACES = ["v1", "v1/gguf", "@acme", "@acme/tiny-chat-q4"]


@pytest.fixture
def arch(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Shelf:
    monkeypatch.delenv("LLM_PRESERVER_ARCHIVE", raising=False)
    built = produced_shelf(tmp_path)
    admit_version(built, tmp_path)
    return built


def place(root: Path, where: str) -> Path:
    """The directory ``where`` names: inside version 1, or the namespace or id level."""
    home = produced_home(root)
    if where.startswith("v1"):
        return version_path(root) / where.removeprefix("v1").lstrip("/")
    return home.parent if where == "@acme" else home


def verify(root: Path, *argv: str) -> tuple[Result, str]:
    result = runner.invoke(app, ["verify", str(root), *argv])
    return result, click.unstyle(result.output)


@pytest.mark.parametrize("where", PLACES)
@pytest.mark.parametrize("name", METADATA_NAMES)
def test_an_os_metadata_file_is_a_note_not_drift(arch: Shelf, name: str, where: str) -> None:
    (place(arch.root, where) / name).write_bytes(b"\x00\x05\x16\x07 finder state")

    result, out = verify(arch.root)

    assert result.exit_code == 0, out
    notes = [line for line in out.splitlines() if "note:" in line and name in line]
    assert notes, out
    assert "unrecorded" not in out and "(drift)" not in out, out
    scoped, out = verify(arch.root, "--repo", PRODUCED_ID)  # @acme/ itself is out of scope
    assert scoped.exit_code == 0, out
    assert "unrecorded" not in out and "(drift)" not in out, out


@pytest.mark.parametrize("where", PLACES)
@pytest.mark.parametrize("name", ["DS_Store", "Thumbs.db.bak", "notes._txt"])
def test_a_name_that_only_resembles_os_metadata_is_still_drift(
    arch: Shelf, name: str, where: str
) -> None:
    (place(arch.root, where) / name).write_bytes(b"left here by hand")

    result, out = verify(arch.root)

    assert result.exit_code == 5, out
    assert name in out, out


def test_removing_a_version_with_metadata_inside_leaves_no_directory_behind(arch: Shelf) -> None:
    for where in ("v1", "v1/gguf"):
        (place(arch.root, where) / ".DS_Store").write_bytes(b"finder state")
        (place(arch.root, where) / "._x").write_bytes(b"appledouble")

    result = runner.invoke(app, ["remove", PRODUCED_ID, str(arch.root), "--version", "1", "--yes"])

    assert result.exit_code == 0, click.unstyle(result.output)
    assert not version_path(arch.root).exists()
    assert not produced_home(arch.root).parent.exists()  # @acme/ pruned once empty


def test_metadata_inside_a_version_does_not_stop_an_identical_re_admission(
    arch: Shelf, tmp_path: Path
) -> None:
    (version_path(arch.root) / ".DS_Store").write_bytes(b"finder state")
    local = make_output(tmp_path, "again.gguf", subdir="again")

    again = admit(arch.root, admit_request(arch, local))

    assert (again.version, again.already_admitted) == (1, True)  # type: ignore[attr-defined]
