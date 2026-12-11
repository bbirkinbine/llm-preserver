"""Writing a pairing directory, whole or not at all (spec 0033 criterion 7).

The directory is assembled as ``pairings/<owner>/<repo>/.tmp-<pid>/``,
every file fsynced, then renamed to its final name in one step. If the
final name was taken in between (another run), the next ``-N`` is
chosen and ``pairing.json`` rewritten with that id. Any other failure
removes the temp directory, so no partial pairing is ever left behind.
"""

import contextlib
import errno
import logging
import os
import shutil
from collections.abc import Callable
from pathlib import Path

from llm_preserver.sources.errors import SourceArchiveError, SourceEnvError

from .models import PAIRING_FILENAME, PAIRING_MD_FILENAME, PairingFile
from .paths import next_free_name, pairings_root, taken_names
from .render_md import render_pairing_md

logger = logging.getLogger(__name__)

_MAX_NAME_ATTEMPTS = 100
_NAME_TAKEN = {errno.EEXIST, errno.ENOTEMPTY}


def write_pairing(
    root: Path, home: Path, base: str, build: Callable[[str], PairingFile]
) -> tuple[Path, PairingFile]:
    """Write a new pairing directory under ``home``.

    Args:
        root: The archive root.
        home: ``pairings/<owner>/<repo>`` of the pairing's model.
        base: The ``<YYYY-MM-DD>-<engine>`` name before any ``-N``.
        build: Makes the pairing for a given directory name (its ``id``).

    Returns:
        The final directory and the pairing written there.

    Raises:
        SourceArchiveError: ``pairings/`` or the model's directory in it
            is a symlink (exit 1).
        SourceEnvError: The directory could not be written (exit 3);
            nothing is left behind.
    """
    _refuse_symlinks(root, home)
    try:
        home.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise SourceEnvError(f"cannot create {home}: {exc.strerror or exc}") from exc
    tmp = home / f".tmp-{os.getpid()}"
    try:
        for _ in range(_MAX_NAME_ATTEMPTS):
            name = next_free_name(base, taken_names(home))
            pairing = build(name)
            _fill(tmp, pairing)
            final = home / name
            try:
                os.rename(tmp, final)  # noqa: PTH104  (the rename is the atomic step)
            except OSError as exc:
                if exc.errno in _NAME_TAKEN and final.exists():
                    continue
                raise
            _fsync_dir(home)
            logger.info("recorded pairing %s at %s", name, final)
            return final, pairing
        raise SourceEnvError(f"could not find a free pairing name under {home}")
    except OSError as exc:
        raise SourceEnvError(f"cannot write a pairing under {home}: {exc.strerror or exc}") from exc
    finally:
        if tmp.exists():
            shutil.rmtree(tmp, ignore_errors=True)


def _fill(tmp: Path, pairing: PairingFile) -> None:
    """(Re)create ``tmp`` holding ``pairing.json`` and ``PAIRING.md``, fsynced."""
    if tmp.exists():
        shutil.rmtree(tmp)
    tmp.mkdir()
    _write_synced(tmp / PAIRING_FILENAME, pairing.to_json_text())
    _write_synced(tmp / PAIRING_MD_FILENAME, render_pairing_md(pairing))
    _fsync_dir(tmp)


def _write_synced(path: Path, text: str) -> None:
    with path.open("x", encoding="utf-8") as handle:
        handle.write(text)
        handle.flush()
        os.fsync(handle.fileno())


def _fsync_dir(directory: Path) -> None:
    """Flush a directory entry change; best effort where unsupported."""
    with contextlib.suppress(OSError):
        fd = os.open(directory, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def _refuse_symlinks(root: Path, home: Path) -> None:
    top = pairings_root(root)
    for path in (top, home.parent, home):
        if path.is_symlink():
            raise SourceArchiveError(f"{path} is a symlink; refusing to write through it")
    if top.exists() and not top.is_dir():
        raise SourceArchiveError(f"{top} is not a directory")
