"""Assembling a version in staging, then one rename into the archive (spec 0036 12, 13, 15).

Under the id's claim (``.staging/@NAMESPACE/NAME``, the spec 0025 claim
``sources`` commands use), the archive is first asked whether a version
already holds this recipe and these outputs (:mod:`.match`, which hashes
the local outputs in place): if one does, intact, nothing is copied or
written (criterion 13). Otherwise a version is built in
``.staging/@NAMESPACE/NAME/admit-<pid>/``: each output copied in and
fsynced, hashed from that staged copy (never from ``LOCAL``) through
the late-bound :func:`llm_preserver.hashing.sha256_of`, and locked
``a-w`` like pulled payload, with one ``output-copy`` and one
``output-hash`` event per output. Each ``--store-aux`` file is copied
to ``recipe/auxiliary/<name>``, and each input license file to its
``recipe/licenses/`` path, the same way (spec 0038); one whose staged
hash differs from its check's refuses the admission at exit 5 once
staging is swept. Then ``recipe/recipe.json`` and
``recipe/configs/`` are written, then the manifest and, last, the
record. The marker is raised to 4, and the directory appears as
``models/@NAMESPACE/NAME/v<N>/`` by one rename, complete or not at all.
A failure (exit 3) removes the staged directory and any empty
``models/@NAMESPACE/NAME/`` or ``models/@NAMESPACE/`` this run created,
so nothing is left; only a run killed outright can leave staging.
"""

import contextlib
import logging
import os
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from llm_preserver.produced.stage_files import (
    RecipeMaterial,
    copy_and_hash,
    fsync_dir,
    store_copies,
    sweep,
    write_recipe,
)
from llm_preserver.pull_record import write_manifest
from llm_preserver.records import save_record
from llm_preserver.render import clean_text
from llm_preserver.sources.errors import SourceArchiveError, SourceEnvError
from llm_preserver.sources.store import hold_claim

from .checks import CheckedOutput
from .ids import ProducedId, existing_versions, produced_dir, staging_leaf, version_dir
from .marker import as_source_error, raise_marker_for_produced
from .match import find_match
from .recipe import Recipe
from .request import AdmittedOutput
from .version_record import version_record

logger = logging.getLogger(__name__)

EventSink = Callable[[str, dict[str, object]], None]


def next_version(root: Path, produced_id: ProducedId) -> int:
    """One more than the highest existing version; 1 for the first."""
    versions = existing_versions(root, produced_id)
    return versions[-1] + 1 if versions else 1


@dataclass(frozen=True)
class Staged:
    """What :func:`stage_version` did.

    Attributes:
        number: The version number (the existing one when already admitted).
        path: The version directory.
        outputs: The outputs as hashed from the staged copies.
        already_admitted: An identical version existed; nothing was written.
        damaged: Versions holding this recipe and these outputs by
            their records whose outputs are missing or resized; a new
            version was written beside them.
    """

    number: int
    path: Path
    outputs: list[AdmittedOutput]
    already_admitted: bool
    damaged: list[int] = field(default_factory=list)


def stage_version(
    root: Path,
    produced_id: ProducedId,
    outputs: list[CheckedOutput],
    recipe: Recipe,
    digests: tuple[str, str],
    material: RecipeMaterial,
    on_event: EventSink | None = None,
) -> Staged:
    """Write a new version of ``produced_id``, whole or not at all.

    Args:
        root: The archive root.
        produced_id: The id.
        outputs: The checked outputs.
        recipe: The recipe to store.
        digests: ``(recipe SHA-256, identity SHA-256)``: the stored
            bytes' hash and :func:`~.recipe.identity_sha256`.
        material: The configs, stored under ``recipe/configs/``, the
            ``--store-aux`` files, copied to ``recipe/auxiliary/``, and the
            license copies, copied to ``recipe/licenses/``.
        on_event: Receives one ``output-copy`` and one ``output-hash``
            event per output, stored aux input and license copy.

    Returns:
        The new version, or the existing identical one (nothing written).

    Raises:
        AdmitRefusedError: A stored aux input or license file changed between its check
            and its staged copy (exit 5); nothing is published and
            staging is swept.
        SourceArchiveError: A directory on the way is a symlink, or the
            marker could not be raised (exit 1).
        SourceClaimHeldError: Another ``admit`` of the id runs (exit 3).
        SourceEnvError: A copy, hash or write failed, or the version
            directory appeared from outside this run (exit 3); nothing
            is left in staging.
    """
    recipe_sha256, identity = digests
    leaf = staging_leaf(root, produced_id)
    home = produced_dir(root, produced_id)
    _refuse_symlinks([leaf.parent, leaf, home.parent, home])
    with hold_claim(leaf, str(produced_id), "admit"):
        number = next_version(root, produced_id)
        try:
            match = find_match(root, produced_id, identity, outputs, on_event)
        except OSError as exc:
            raise SourceEnvError(f"cannot hash an output in place: {exc.strerror or exc}") from exc
        if match.intact is not None:
            logger.info("%s v%d already holds this recipe and outputs", produced_id, match.intact)
            same = match.intact
            held = [AdmittedOutput(o.path, o.size, match.hashes[o.path]) for o in outputs]
            return Staged(same, version_dir(root, produced_id, same), held, True, match.damaged)
        work = leaf / f"admit-{os.getpid()}"
        try:
            work.mkdir()
        except OSError as exc:
            raise SourceEnvError(
                f"cannot create the staging directory {work}: {exc.strerror or exc}; "
                "a leftover from a killed run is never deleted automatically"
            ) from exc
        try:
            admitted = [copy_and_hash(output, work, on_event) for output in outputs]
            store_copies([*material.stored_aux, *material.license_copies], work, on_event)
            write_recipe(work, recipe, material.configs)
            record = version_record(produced_id, number, recipe, recipe_sha256, admitted, outputs)
            write_manifest(work, record)
            save_record(record, work)
            fsync_dir(work)
            final = _publish(root, produced_id, number, work)
        except OSError as exc:
            raise SourceEnvError(_write_failure(exc, work, f"{produced_id} v{number}")) from exc
        finally:
            sweep(work)
    logger.info("admitted %s v%d at %s", produced_id, number, final)
    return Staged(number, final, admitted, False, match.damaged)


def _write_failure(exc: OSError, work: Path, version: str) -> str:
    """The exit-3 message for a failed staging step, naming the file when the OS did.

    A file outside ``work`` is a source being read (a ``--store-aux``
    file or an archived license file); one inside it is the staged copy.
    """
    reason = exc.strerror or str(exc)
    if not isinstance(exc.filename, (str, bytes, os.PathLike)):
        return f"cannot write {version}: {reason}"
    failed = Path(os.fsdecode(exc.filename))
    shown = clean_text(str(failed), single_line=True)
    if failed.is_relative_to(work):
        return f"cannot write {version}: {reason}: {shown}"
    return f"cannot read {shown} while writing {version}: {reason}; nothing was admitted"


def _publish(root: Path, produced_id: ProducedId, number: int, work: Path) -> Path:
    """Raise the marker, then rename ``work`` to ``v<number>``; never over anything.

    On any failure, ``models/@NAMESPACE/NAME/`` and ``models/@NAMESPACE/``
    are removed when this run created them and they are still empty.
    """
    as_source_error(root, raise_marker_for_produced)
    final = version_dir(root, produced_id, number)
    created = [path for path in (final.parent, final.parent.parent) if not os.path.lexists(path)]
    try:
        final.parent.mkdir(parents=True, exist_ok=True)
        _refuse_symlinks([final.parent.parent, final.parent])
        # os.rename succeeds onto an empty directory on Linux; versions are
        # never rewritten, so anything already there is refused.
        if os.path.lexists(final):
            raise SourceEnvError(
                f"{final} appeared while this admit ran; a version is never written over, "
                "so nothing was admitted (run admit again)"
            )
        os.rename(work, final)  # noqa: PTH104  (the rename is the atomic step)
    except BaseException:
        for directory in created:  # innermost first; rmdir only removes an empty one
            with contextlib.suppress(OSError):
                directory.rmdir()
        raise
    fsync_dir(final.parent)
    return final


def _refuse_symlinks(paths: list[Path]) -> None:
    for path in paths:
        if path.is_symlink():
            raise SourceArchiveError(f"{path} is a symlink; refusing to write through it")
        if path.exists() and not path.is_dir():
            raise SourceArchiveError(f"{path} is not a directory; refusing to use it")
