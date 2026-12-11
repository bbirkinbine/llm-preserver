"""Writing a result file into a pairing's ``tests/`` (spec 0035 criterion 8).

The name is the run's UTC start time, ``<YYYYMMDDTHHMMSSZ>.json``, or
``-2``, ``-3`` ... after the stamp when a run started in the same second
already holds it. It is
claimed exclusively (``O_CREAT | O_EXCL``), the content is written to
a temporary file created exclusively in ``tests/`` (``.tmp-`` plus a
random suffix, :func:`tempfile.mkstemp`; a PID would repeat across hosts
sharing one archive) and fsynced, then renamed over the claimed name;
no hard links, which a CIFS share may refuse. Only that temporary file
is ever removed. ``pairing.json`` and
``PAIRING.md`` are never touched, and a written result is never
rewritten or deleted.
"""

import contextlib
import logging
import os
import stat
import tempfile
from datetime import UTC
from pathlib import Path

from llm_preserver.pairings.result_file import RESULTS_DIRNAME, PairTestResult
from llm_preserver.sources.errors import SourceEnvError

logger = logging.getLogger(__name__)

MAX_SAME_SECOND = 1000
"""How many results one start second may hold before a write is refused."""


def result_name(result: PairTestResult, number: int = 1) -> str:
    """``<YYYYMMDDTHHMMSSZ>[-N].json`` from the run's start time.

    Args:
        result: The result to name.
        number: 1 for the plain stamp; 2 and up for a same-second collision.
    """
    stamp = result.started_at.astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")
    return f"{stamp}.json" if number == 1 else f"{stamp}-{number}.json"


def write_result(pairing_dir: Path, result: PairTestResult) -> Path:
    """Write ``result`` as a new file under ``<pairing_dir>/tests/``.

    Args:
        pairing_dir: The tested pairing's directory.
        result: The result to write.

    Returns:
        The written file.

    Raises:
        SourceEnvError: ``tests/`` is a symlink or not a directory,
            every same-second name is taken, or the file could not be
            written (exit 3).
    """
    tests = pairing_dir / RESULTS_DIRNAME
    if tests.is_symlink():
        raise SourceEnvError(f"{tests} is a symlink; refusing to write a result through it")
    tmp: Path | None = None
    try:
        tests.mkdir(exist_ok=True)
        final = _claim(tests, result)
        try:
            fd, name = tempfile.mkstemp(dir=tests, prefix=".tmp-")
            tmp = Path(name)
            _match_mode(fd, final)
            _write_synced(fd, result.to_json_text())
            tmp.replace(final)
            tmp = None  # renamed: nothing of ours is left to remove
        except BaseException:  # a write error, or Ctrl-C mid-write: leave no claimed name
            with contextlib.suppress(OSError):
                final.unlink()
            raise
    except OSError as exc:
        raise SourceEnvError(
            f"cannot write the test result under {tests}: {exc.strerror or exc}"
        ) from exc
    finally:
        if tmp is not None:
            with contextlib.suppress(OSError):
                tmp.unlink()
    _fsync_dir(tests)
    logger.info("wrote test result %s", final)
    return final


def _claim(tests: Path, result: PairTestResult) -> Path:
    """Create the first free name for ``result`` empty and exclusively; return it.

    Raises:
        FileExistsError: :data:`MAX_SAME_SECOND` names are all taken.
        OSError: The name could not be created.
    """
    for number in range(1, MAX_SAME_SECOND + 1):
        path = tests / result_name(result, number)
        try:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
        except FileExistsError:
            continue
        os.close(fd)
        return path
    raise FileExistsError(f"{MAX_SAME_SECOND} results already started in this second")


def _match_mode(fd: int, claimed: Path) -> None:
    """Give the ``mkstemp`` file (0600) the claimed name's mode; best effort (CIFS)."""
    with contextlib.suppress(OSError):
        os.fchmod(fd, stat.S_IMODE(claimed.stat().st_mode))


def _write_synced(fd: int, text: str) -> None:
    """Write ``text`` to the open descriptor ``fd``, fsync, and close it."""
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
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
