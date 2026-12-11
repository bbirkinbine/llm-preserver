"""Loading and saving ``sources/sources.json``, and the claims around it.

Spec 0031 criteria 7 and 9c. A ``schema_version`` newer than this tool
is reported as newer at exit 1 ("upgrade"), never as corrupt, even when
the rest of the file is a shape this tool cannot parse (the issue #69
precedent). Spec 0034 criterion 7 splits reading in two: writers load
through the strict :func:`load_sources`, which refuses every newer file;
read-only callers use :func:`read_sources`, which also reads a newer
file whose ``min_reader_version`` this tool meets. A save is atomic
(tmp file, fsync, rename), so a failure mid-save leaves the previous
file whole.

Every read-modify-write holds a short claim on ``sources/`` (spec
0025's marker, ``sources/.llm-preserver-pull.json``), so concurrent
``add``\\ s of different repos cannot lose an entry. That claim is held
for milliseconds, so a held one is retried for about
:data:`CLAIM_RETRY_SECONDS` before the command refuses. No claim lives
under ``.staging/``, where ``verify --staging`` would list it as an
abandoned download.
"""

import contextlib
import json
import os
import time
from collections.abc import Callable, Iterator
from pathlib import Path

from pydantic import ValidationError

from llm_preserver.file_versions import reader_verdict
from llm_preserver.hub import PullEnvError
from llm_preserver.pull_claim import claim_pull
from llm_preserver.pull_marker import PullInProgressError
from llm_preserver.records import MAX_METADATA_BYTES
from llm_preserver.render import clean_text
from llm_preserver.sources.errors import SourceArchiveError, SourceClaimHeldError, SourceEnvError
from llm_preserver.sources.models import (
    SOURCES_MIN_READER_VERSION,
    SOURCES_SCHEMA_VERSION,
    SourcesFile,
)
from llm_preserver.sources.urls import SOURCES_DIRNAME

SOURCES_FILENAME = "sources.json"
SOURCES_CLAIM_ID = f"{SOURCES_DIRNAME}/{SOURCES_FILENAME}"

CLAIM_RETRY_SECONDS = 5.0
"""How long a held ``sources.json`` claim is waited out (criterion 9c)."""
CLAIM_RETRY_INTERVAL = 0.1
"""Seconds between attempts to take a held ``sources.json`` claim."""
claim_sleep: Callable[[float], None] = time.sleep
"""The wait between attempts; tests replace it to stay fast."""


def sources_root(root: Path) -> Path:
    """The archive's ``sources/`` directory (it may not exist yet)."""
    return root / SOURCES_DIRNAME


def sources_file(root: Path) -> Path:
    """The archive's ``sources/sources.json`` path."""
    return sources_root(root) / SOURCES_FILENAME


def require_real_dirs(root: Path, repo: Path) -> None:
    """Refuse unless every existing directory from ``sources/`` to ``repo`` is real.

    A symlinked ``sources/<host>`` (or owner, or repo) directory would
    steer git's writes, or a size walk, outside the archive. Components
    that do not exist yet are fine: this tool creates them.

    Raises:
        SourceArchiveError: A component is a symlink or not a directory,
            or ``repo`` is not under ``sources/`` (exit 1).
    """
    base = sources_root(root)
    try:
        parts = repo.relative_to(base).parts
    except ValueError:
        raise SourceArchiveError(f"{repo} is not under {base}; refusing to use it") from None
    for depth in range(len(parts) + 1):
        path = base.joinpath(*parts[:depth])
        if path.is_symlink():
            raise SourceArchiveError(
                f"{path} is a symlink; refusing to use it (every directory under {base} "
                "must be a real directory)"
            )
        if not path.exists():
            return
        if not path.is_dir():
            raise SourceArchiveError(f"{path} is not a directory; refusing to use it")


@contextlib.contextmanager
def hold_claim(leaf: Path, claim_id: str, activity: str) -> Iterator[None]:
    """Hold the spec 0025 claim on ``leaf`` for the body of the ``with``.

    A held claim becomes :class:`SourceClaimHeldError`, an unjudgeable
    one :class:`SourceEnvError` (both exit 3), with the claim's own
    message, which names ``activity``.

    Raises:
        SourceClaimHeldError: Another run holds the claim.
        SourceEnvError: The claim could not be created or judged.
    """
    with contextlib.ExitStack() as stack:
        try:
            stack.enter_context(claim_pull(leaf, claim_id, activity=activity))
        except PullInProgressError as exc:
            raise SourceClaimHeldError(clean_text(str(exc), single_line=True)) from exc
        except PullEnvError as exc:
            raise SourceEnvError(clean_text(str(exc), single_line=True)) from exc
        yield


def load_sources(root: Path) -> SourcesFile:
    """Read ``sources.json`` for a writer; an archive without one has no sources.

    Strict: a file newer than this tool is refused even when its
    ``min_reader_version`` would let :func:`read_sources` read it,
    because a rewrite would drop the fields this tool does not know
    (spec 0034 criterion 7). Never creates anything.

    Raises:
        SourceArchiveError: The file (or ``sources/``) is a symlink,
            unreadable, newer than this tool, or not a valid
            ``sources.json`` (exit 1).
    """
    raw = _read_raw(root)
    if raw is None:
        return SourcesFile()
    path, loaded = raw
    if reader_verdict(loaded, SOURCES_SCHEMA_VERSION) != "current":
        raise _newer_error(path, loaded)
    return _validated(path, loaded)


def read_sources(root: Path) -> SourcesFile:
    """Read ``sources.json`` for a read-only caller (spec 0034 criterion 7).

    A newer file whose ``min_reader_version`` this tool meets is read,
    its unknown fields ignored at every nesting level; a newer one this
    tool still cannot validate is reported as newer, never as invalid.
    The result must never be saved: writers use :func:`load_sources`.

    Raises:
        SourceArchiveError: The file (or ``sources/``) is a symlink,
            unreadable, needs a newer reader, or (when current) is not
            a valid ``sources.json`` (exit 1).
    """
    raw = _read_raw(root)
    if raw is None:
        return SourcesFile()
    path, loaded = raw
    verdict = reader_verdict(loaded, SOURCES_SCHEMA_VERSION)
    if verdict == "newer":
        raise _newer_error(path, loaded)
    if verdict == "readable":
        try:
            return SourcesFile.model_validate(loaded, extra="ignore")
        except ValidationError as exc:
            raise _newer_error(path, loaded) from exc
    return _validated(path, loaded)


def _read_raw(root: Path) -> tuple[Path, object] | None:
    """``(path, parsed JSON)`` of ``sources.json``, or None when there is none.

    Raises:
        SourceArchiveError: A symlink, an implausible size, or a file
            that cannot be read or parsed.
    """
    path = sources_file(root)
    if sources_root(root).is_symlink() or path.is_symlink():
        raise SourceArchiveError(f"{path} (or its directory) is a symlink; refusing to read it")
    if not path.exists():
        return None
    try:
        if path.stat().st_size > MAX_METADATA_BYTES:
            raise SourceArchiveError(f"{path} is implausibly large; refusing to read it")
        loaded: object = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise SourceArchiveError(f"cannot read {path}: {exc}") from exc
    return path, loaded


def _newer_error(path: Path, loaded: object) -> SourceArchiveError:
    """The "newer than this tool, upgrade" refusal (exit 1)."""
    claimed = loaded.get("schema_version") if isinstance(loaded, dict) else None
    return SourceArchiveError(
        f"{path} has schema_version {claimed}, newer than this tool's "
        f"{SOURCES_SCHEMA_VERSION}; upgrade llm-preserver to use it"
    )


def _validated(path: Path, loaded: object) -> SourcesFile:
    """``loaded`` as a strict :class:`SourcesFile`.

    Raises:
        SourceArchiveError: Not a valid ``sources.json`` (exit 1).
    """
    try:
        return SourcesFile.model_validate(loaded)
    except ValidationError as exc:
        errors = exc.errors(include_input=False, include_url=False)
        where = ".".join(str(part) for part in errors[0]["loc"]) if errors else "<root>"
        raise SourceArchiveError(
            f"{path} is not a valid sources.json ({len(errors)} problem(s); first at {where})"
        ) from exc


def save_sources(root: Path, sources: SourcesFile) -> None:
    """Atomically replace ``sources.json`` with ``sources``.

    The caller holds the ``sources/`` claim (see :func:`update_sources`).
    Every save writes this tool's ``schema_version`` and
    ``min_reader_version`` (spec 0034 criterion 2).

    Raises:
        SourceArchiveError: ``sources`` claims a schema newer than this
            tool (exit 1); nothing is written.
        SourceEnvError: The file could not be written (exit 3); the
            previous file is left whole.
    """
    path = sources_file(root)
    if sources.schema_version > SOURCES_SCHEMA_VERSION:
        raise _newer_error(path, {"schema_version": sources.schema_version})
    dumped = sources.model_dump(mode="json")
    dumped.update(
        schema_version=SOURCES_SCHEMA_VERSION, min_reader_version=SOURCES_MIN_READER_VERSION
    )
    tmp = path.with_name(f".{SOURCES_FILENAME}.{os.getpid()}.tmp")
    text = json.dumps(dumped, indent=2) + "\n"
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with tmp.open("w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        # os.replace, not Path.replace: the rename is the atomic step.
        os.replace(tmp, path)  # noqa: PTH105
    except OSError as exc:
        with contextlib.suppress(OSError):
            tmp.unlink()
        raise SourceEnvError(f"cannot write {path}: {exc.strerror or exc}") from exc


def update_sources(root: Path, change: Callable[[SourcesFile], None]) -> SourcesFile:
    """Load, ``change`` in place, and save ``sources.json`` under its claim.

    Returns:
        The file as saved.

    Raises:
        SourceArchiveError: The current file cannot be read.
        SourceEnvError: The claim stayed held for
            :data:`CLAIM_RETRY_SECONDS`, or the save failed.
    """
    with _hold_sources_claim(root):
        current = load_sources(root)
        change(current)
        save_sources(root, current)
    return current


@contextlib.contextmanager
def _hold_sources_claim(root: Path) -> Iterator[None]:
    """Hold the ``sources.json`` claim, retrying a held one for about 5 seconds.

    Raises:
        SourceEnvError: Still held after the retries, or the claim could
            not be created (not retried).
    """
    waits = max(1, round(CLAIM_RETRY_SECONDS / CLAIM_RETRY_INTERVAL))
    with contextlib.ExitStack() as stack:
        for attempt in range(waits + 1):
            try:
                stack.enter_context(
                    claim_pull(sources_root(root), SOURCES_CLAIM_ID, activity="update")
                )
                break
            except PullInProgressError as exc:
                if attempt == waits:
                    raise SourceEnvError(clean_text(str(exc), single_line=True)) from exc
                claim_sleep(CLAIM_RETRY_INTERVAL)
            except PullEnvError as exc:
                raise SourceEnvError(clean_text(str(exc), single_line=True)) from exc
        yield
