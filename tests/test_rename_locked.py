"""Tests for ``file_locks.rename_locked`` (spec 0027 pass 2).

``pull --replace`` keeps the archived copy of a changed file by renaming
it aside, in the same directory, to a dated name. That file is locked
payload (ADR 0001): ``chmod a-w`` everywhere, and on an SMB share on
macOS the lock comes back as the BSD user-immutable flag, on which
``rename(2)`` fails with EPERM. ``rename_locked`` borrows the lock and
gives it back, like ``unlink_locked``:

- it never overwrites — an existing ``dst`` (a dangling symlink
  included) raises ``FileExistsError`` and is left untouched;
- the renamed file ends with no write bits and with any immutable bits
  the source had;
- a failed rename propagates and leaves the source as locked as it was.

**Coverage gap:** the immutable-flag tests are marked
``skipif(not hasattr(os, "chflags"))``. BSD file flags do not exist on
Linux, so those tests never run on Linux CI; a green CI says nothing
about the flag-handling path. They run on macOS.
"""

import contextlib
import errno
import os
import stat
from collections.abc import Iterator
from pathlib import Path

import pytest

from llm_preserver.file_locks import rename_locked

needs_chflags = pytest.mark.skipif(
    not hasattr(os, "chflags"), reason="BSD file flags are macOS/BSD only"
)

OLD = b"the template that shipped with the weights"


@pytest.fixture
def files(tmp_path: Path) -> Iterator[tuple[Path, Path]]:
    """A source file and a free destination name in one directory."""
    directory = tmp_path / "hf-snapshot"
    directory.mkdir()
    src = directory / "chat_template.jinja"
    src.write_bytes(OLD)
    yield src, directory / "chat_template.jinja.superseded-2026-11-20"
    chflags = getattr(os, "chflags", None)
    for path in tmp_path.rglob("*"):
        with contextlib.suppress(OSError):
            if chflags is not None and not path.is_symlink():
                chflags(path, path.stat().st_flags & ~stat.UF_IMMUTABLE)
            if not path.is_symlink():
                path.chmod(0o755 if path.is_dir() else 0o644)


def set_immutable(path: Path) -> None:
    os.chflags(path, path.stat().st_flags | stat.UF_IMMUTABLE)


def is_immutable(path: Path) -> bool:
    return bool(path.stat().st_flags & stat.UF_IMMUTABLE)


def fail_every_rename(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*_args: object, **_kwargs: object) -> None:
        raise OSError(errno.EIO, "simulated rename failure")

    # Path.rename and Path.replace call these; os.link covers a
    # link-then-unlink implementation of a no-overwrite rename.
    for name in ("rename", "replace", "link"):
        monkeypatch.setattr(os, name, refuse)


def test_moves_the_bytes_to_the_new_name(files: tuple[Path, Path]) -> None:
    src, dst = files

    rename_locked(src, dst)

    assert not src.exists()
    assert dst.read_bytes() == OLD


def test_renames_a_file_with_no_write_bits(files: tuple[Path, Path]) -> None:
    src, dst = files
    src.chmod(0o444)

    rename_locked(src, dst)

    assert dst.read_bytes() == OLD


def test_the_renamed_file_has_no_write_bits(files: tuple[Path, Path]) -> None:
    src, dst = files
    src.chmod(0o644)

    rename_locked(src, dst)

    assert dst.stat().st_mode & 0o222 == 0


def test_an_existing_destination_is_refused_and_left_untouched(
    files: tuple[Path, Path],
) -> None:
    src, dst = files
    dst.write_bytes(b"an earlier copy that must survive")

    with pytest.raises(FileExistsError):
        rename_locked(src, dst)

    assert dst.read_bytes() == b"an earlier copy that must survive"
    assert src.read_bytes() == OLD


def test_a_dangling_symlink_at_the_destination_counts_as_existing(
    files: tuple[Path, Path], tmp_path: Path
) -> None:
    src, dst = files
    dst.symlink_to(tmp_path / "nowhere")

    with pytest.raises(FileExistsError):
        rename_locked(src, dst)

    assert dst.is_symlink()
    assert dst.readlink() == tmp_path / "nowhere"
    assert src.read_bytes() == OLD


def test_a_failed_rename_propagates_and_keeps_the_source(
    files: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    src, dst = files
    fail_every_rename(monkeypatch)

    with pytest.raises(OSError, match="simulated rename failure"):
        rename_locked(src, dst)

    monkeypatch.undo()
    assert src.read_bytes() == OLD
    assert not os.path.lexists(dst)


@needs_chflags
def test_renames_a_file_carrying_the_immutable_flag(files: tuple[Path, Path]) -> None:
    src, dst = files
    set_immutable(src)

    rename_locked(src, dst)

    assert not os.path.lexists(src)
    assert dst.read_bytes() == OLD


@needs_chflags
def test_the_renamed_file_keeps_the_immutable_flag(files: tuple[Path, Path]) -> None:
    src, dst = files
    set_immutable(src)

    rename_locked(src, dst)

    assert is_immutable(dst)


@needs_chflags
def test_a_mutable_source_is_not_made_immutable(files: tuple[Path, Path]) -> None:
    # The lock is borrowed and returned, never added: only bits the
    # source carried come back.
    src, dst = files

    rename_locked(src, dst)

    assert not is_immutable(dst)


@needs_chflags
def test_a_failed_rename_leaves_the_source_immutable(
    files: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    src, dst = files
    set_immutable(src)
    fail_every_rename(monkeypatch)

    with pytest.raises(OSError, match="simulated rename failure"):
        rename_locked(src, dst)

    monkeypatch.undo()
    assert is_immutable(src)


@needs_chflags
def test_a_refused_destination_leaves_the_source_immutable(files: tuple[Path, Path]) -> None:
    src, dst = files
    set_immutable(src)
    dst.write_bytes(b"an earlier copy")

    with pytest.raises(FileExistsError):
        rename_locked(src, dst)

    assert is_immutable(src)
