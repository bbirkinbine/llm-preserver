"""Checks of the copies a produced version stores beside its recipe (spec 0038 criterion 6).

A recipe names each copy it keeps
(:func:`llm_preserver.produced.stored_copies.stored_copies`): every aux
input marked ``stored`` (``recipe/auxiliary/<name>``) is checked like an
output: existence and size always, then, unless ``--quick``, a streamed re-hash through the
late-bound :func:`llm_preserver.hashing.sha256_of` with the same
per-file progress events outputs fire. A copy marked ``always_hash`` (a
license copy, small like a config) is hashed under ``--quick`` too,
without progress events. A missing, resized or changed copy is drift
naming its path. Nothing here writes.
"""

from pathlib import Path

from llm_preserver import hashing
from llm_preserver.produced.index import IndexedVersion
from llm_preserver.produced.stored_copies import StoredCopy, stored_copies
from llm_preserver.verify.models import Problem, ProgressEvents


def stored_problems(entry: IndexedVersion, quick: bool, events: ProgressEvents) -> list[Problem]:
    """Each stored copy against the recipe; one problem per missing or changed copy.

    Args:
        entry: The readable version.
        quick: Check sizes only, except for copies marked ``always_hash``.
        events: Progress hooks, fired for each copy hashed on a full run.

    Returns:
        One problem naming each failing copy; empty when all are intact.
    """
    problems: list[Problem] = []
    for copy in stored_copies(entry.recipe):
        detail = _check_copy(entry.path, copy, quick, events)
        if detail is not None:
            problems.append(Problem.in_file(copy.rel, detail))
    return problems


def _check_copy(
    version_dir: Path, copy: StoredCopy, quick: bool, events: ProgressEvents
) -> str | None:
    """What is wrong with one stored copy, or None when it is intact."""
    target = version_dir / copy.rel
    try:
        escapes = target.is_symlink() or not target.resolve().is_relative_to(version_dir.resolve())
        if escapes:
            return "is (or crosses) a symlink; refusing to read it"
        if not target.is_file():
            return "stored by the recipe but missing from disk"
        disk_size = target.stat().st_size
    except OSError as exc:
        return f"unreadable: {exc}"
    if disk_size != copy.size:
        return f"size mismatch: the recipe says {copy.size} bytes, disk has {disk_size}"
    if quick and not copy.always_hash:
        return None
    progress = None if quick else events.on_file_bytes
    if not quick and events.on_file_start is not None:
        events.on_file_start(copy.rel, copy.size)
    try:
        disk_hash = hashing.sha256_of(target, progress=progress)
    except OSError as exc:
        return f"unreadable: {exc}"
    if disk_hash != copy.sha256.lower():
        return f"hash mismatch: the recipe pins {copy.sha256}, disk hashes to {disk_hash}"
    return None
