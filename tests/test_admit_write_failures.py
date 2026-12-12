"""``admit`` write failures leave nothing half-written (spec 0036 criteria 1, 12).

A write failure is exit 3 (criterion 1). Whatever fails, the staged
directory is swept, the id's claim is released, no version appears,
and no ``models/@NAMESPACE/NAME/`` directory this run created is left
empty. Covered: the disk filling during the copy (``ENOSPC``), the
publishing rename failing, and the version directory appearing from
outside the run after the checks (``lexists`` refusal: a version is
never written over anything).

Seams: the copy through ``shutil.copyfileobj``, the publishing rename
through ``os.rename`` (only a rename onto ``v1`` is failed), and the
late-bound ``llm_preserver.hashing.sha256_of`` (to plant ``v1`` after
the checks).

Expected red (review round 1 fixes): a failed rename leaves an empty
``models/@acme/tiny-chat-q4/``; the planted ``v1`` is exit 1 today. The
``ENOSPC`` test pins behavior the change must keep.
"""

import errno
import os
import shutil
from pathlib import Path

import pytest
from pairing_shapes import Shelf
from produced_shapes import (
    NAMESPACE_DIR,
    admit,
    admit_request,
    make_output,
    produced_home,
    produced_shelf,
    staged_dirs,
    version_path,
)
from pull_claim_shapes import MARKER_NAME


@pytest.fixture
def arch(tmp_path: Path) -> Shelf:
    return produced_shelf(tmp_path)


def failed_admit(arch: Shelf, tmp_path: Path) -> Exception:
    from llm_preserver.sources.errors import SourceError

    with pytest.raises(SourceError) as info:
        admit(arch.root, admit_request(arch, make_output(tmp_path)))
    return info.value


def assert_nothing_left(root: Path) -> None:
    assert staged_dirs(root) == []
    assert not (root / ".staging" / NAMESPACE_DIR / "tiny-chat-q4" / MARKER_NAME).exists()


def test_a_full_disk_during_the_copy_is_exit_three_with_nothing_left(
    arch: Shelf, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def full(source: object, target: object, *args: object) -> None:
        target.write(b"partial")  # type: ignore[attr-defined]
        raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))

    monkeypatch.setattr(shutil, "copyfileobj", full)

    error = failed_admit(arch, tmp_path)

    assert error.exit_code == 3, error  # type: ignore[attr-defined]
    assert os.strerror(errno.ENOSPC) in str(error)
    assert_nothing_left(arch.root)
    assert not (arch.root / "models" / NAMESPACE_DIR).exists()


def test_a_failed_publishing_rename_is_exit_three_leaving_no_empty_id_directory(
    arch: Shelf, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real_rename = os.rename

    def failing(src: object, dst: object, *args: object, **kwargs: object) -> None:
        if Path(str(dst)).name == "v1":
            raise OSError(errno.EIO, os.strerror(errno.EIO))
        real_rename(src, dst, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(os, "rename", failing)

    error = failed_admit(arch, tmp_path)

    assert error.exit_code == 3, error  # type: ignore[attr-defined]
    assert_nothing_left(arch.root)
    assert not produced_home(arch.root).exists()
    assert not (arch.root / "models" / NAMESPACE_DIR).exists()


def test_a_version_directory_appearing_after_the_checks_is_never_written_over(
    arch: Shelf, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from llm_preserver import hashing

    real_hash = hashing.sha256_of
    planted = version_path(arch.root)

    def plant_then_hash(path: Path, progress: object = None) -> str:
        planted.mkdir(parents=True, exist_ok=True)  # another writer, after the checks
        return real_hash(path, progress)  # type: ignore[arg-type]

    monkeypatch.setattr(hashing, "sha256_of", plant_then_hash)

    error = failed_admit(arch, tmp_path)

    assert error.exit_code == 3, error  # type: ignore[attr-defined]
    assert_nothing_left(arch.root)
    assert list(planted.iterdir()) == []  # left as found, nothing renamed into it
    assert not version_path(arch.root, 2).exists()
