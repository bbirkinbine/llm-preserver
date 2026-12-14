"""The file writes of a staged version: copies, the recipe, and the sweep (spec 0036 12, 15).

:func:`llm_preserver.produced.stage.stage_version` drives these inside
``.staging/@NAMESPACE/NAME/admit-<pid>/``. Each output, and each stored
aux input (``recipe/auxiliary/<name>``) and license copy
(``recipe/licenses/...``, spec 0038), is copied in and fsynced,
hashed from the staged copy through the late-bound
:func:`llm_preserver.hashing.sha256_of`, and locked ``a-w``; a stored
copy whose hash or size differs from the check's refuses the admission (exit 5,
"changed during admit"). The recipe and its configs are written as new
files; a directory that was not renamed away is swept, locked files
included.
"""

import contextlib
import os
import shutil
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from llm_preserver import hashing
from llm_preserver.file_locks import unlink_locked
from llm_preserver.pairings.problems import Problem
from llm_preserver.produced.checks import AdmitRefusedError, CheckedOutput
from llm_preserver.produced.recipe import (
    CONFIGS_DIRNAME,
    RECIPE_DIRNAME,
    RECIPE_FILENAME,
    Recipe,
    canonical_bytes,
)
from llm_preserver.produced.recipe_checks import (
    CheckedConfig,
    StoredSource,
    changed_during_admit,
)
from llm_preserver.produced.request import AdmittedOutput
from llm_preserver.render import clean_text

_COPY_CHUNK_BYTES = 1 << 20

EventSink = Callable[[str, dict[str, object]], None]


@dataclass(frozen=True)
class RecipeMaterial:
    """What a version stores beside its recipe (spec 0038).

    Attributes:
        configs: The checked configs, stored under ``recipe/configs/``.
        stored_aux: The ``--store-aux`` files, copied to ``recipe/auxiliary/``.
        license_copies: The input models' license files, copied to
            ``recipe/licenses/``, one per ``stored_as``.
    """

    configs: list[CheckedConfig] = field(default_factory=list)
    stored_aux: list[StoredSource] = field(default_factory=list)
    license_copies: list[StoredSource] = field(default_factory=list)


def copy_and_hash(output: CheckedOutput, work: Path, on_event: EventSink | None) -> AdmittedOutput:
    """Copy one output into staging, fsync it, hash the copy, and lock it.

    Args:
        output: The checked output to copy.
        work: The staging directory.
        on_event: Receives the ``output-copy`` and ``output-hash`` events.

    Returns:
        The output as hashed from its staged copy.

    Raises:
        OSError: The copy, fsync, hash or chmod failed.
    """
    sha256, size = copy_hash_lock(
        output.local, work / output.path, output.path, output.size, on_event
    )
    return AdmittedOutput(path=output.path, size=size, sha256=sha256)


def store_copies(sources: list[StoredSource], work: Path, on_event: EventSink | None) -> None:
    """Copy each stored source to ``work/<rel>``; refuse when a staged hash or size differs.

    Args:
        sources: The files to store, each with the hash its check took.
        work: The staging directory.
        on_event: Receives the ``output-copy`` and ``output-hash`` events,
            with the path inside the version.

    Raises:
        AdmitRefusedError: A staged copy's hash or size differs from the
            check's: the file changed during the admission (exit 5).
        OSError: A copy, fsync, hash or chmod failed.
    """
    problems: list[Problem] = []
    for source in sources:
        sha256, size = copy_hash_lock(
            source.local, work / source.rel, source.rel, source.size, on_event
        )
        if sha256 != source.sha256:
            detail = f"the check hashed it to {source.sha256}, the copy hashes to {sha256}"
        elif size != source.size:
            detail = f"the check saw {source.size} bytes, the copy holds {size}"
        else:
            continue
        label = clean_text(source.label, single_line=True)
        problems.append(Problem(5, label, changed_during_admit(detail)))
    if problems:
        raise AdmitRefusedError(problems, next_steps=[])


def copy_hash_lock(
    src: Path, target: Path, rel: str, size: int, on_event: EventSink | None
) -> tuple[str, int]:
    """Copy ``src`` to the new file ``target``, fsync it, hash the copy, and lock it ``a-w``.

    Args:
        src: The local file (never changed).
        target: The staged copy to create.
        rel: The copy's path inside the version, for the events.
        size: The size the check saw, for the ``output-copy`` event.
        on_event: Receives one ``output-copy`` and one ``output-hash`` event.

    Returns:
        ``(sha256, size)`` of the staged copy.

    Raises:
        OSError: The copy, fsync, hash or chmod failed, or ``target`` exists.
    """
    target.parent.mkdir(parents=True, exist_ok=True)
    if on_event is not None:
        on_event("output-copy", {"path": rel, "size": size})
    with src.open("rb") as source, target.open("xb") as copy:
        shutil.copyfileobj(source, copy, _COPY_CHUNK_BYTES)
        copy.flush()
        os.fsync(copy.fileno())
    if on_event is not None:
        on_event("output-hash", {"path": rel})
    sha256 = hashing.sha256_of(target)
    target.chmod(target.stat().st_mode & ~0o222)
    return sha256, target.stat().st_size


def write_recipe(work: Path, recipe: Recipe, configs: list[CheckedConfig]) -> None:
    """``recipe/recipe.json`` (canonical bytes) and each config under ``recipe/configs/``.

    Raises:
        OSError: A directory or file could not be created or written.
    """
    recipe_dir = work / RECIPE_DIRNAME
    (recipe_dir / CONFIGS_DIRNAME).mkdir(parents=True)
    write_new(recipe_dir / RECIPE_FILENAME, canonical_bytes(recipe))
    for config in configs:
        write_new(recipe_dir / CONFIGS_DIRNAME / config.name, config.content)


def write_new(path: Path, content: bytes) -> None:
    """Write ``content`` to a new file and fsync it.

    Raises:
        OSError: The file exists already or could not be written.
    """
    with path.open("xb") as handle:
        handle.write(content)
        handle.flush()
        os.fsync(handle.fileno())


def sweep(work: Path) -> None:
    """Remove a staged directory that was not renamed away, locked files included."""
    if not work.exists():
        return
    for directory, dirnames, filenames in os.walk(work, topdown=False):
        for name in filenames:
            with contextlib.suppress(OSError):
                unlink_locked(Path(directory) / name)
        for name in dirnames:
            with contextlib.suppress(OSError):
                (Path(directory) / name).rmdir()
    with contextlib.suppress(OSError):
        work.rmdir()


def fsync_dir(directory: Path) -> None:
    """Flush a directory entry change; best effort where unsupported."""
    with contextlib.suppress(OSError):
        fd = os.open(directory, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
