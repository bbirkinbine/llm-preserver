"""The produced-versions half of ``verify`` (spec 0036 criterion 18).

For every version under ``models/@NAMESPACE/NAME/v<N>/``: each output
is checked against the version's record as hub payload is (existence,
size, then a re-hash; ``--quick`` stops at size); the recipe, each
stored config, the manifest and the absence of unrecorded files are
checked by :mod:`llm_preserver.verify.produced_files`; each copy the
recipe stores (``recipe/auxiliary/<name>``, spec 0038) is checked like an
output by :mod:`llm_preserver.verify.produced_stored`; each recipe input
must still be archived with its pinned SHA-256 (a superseded copy that
keeps it counts, as for pairings) and the tool commit must still
resolve in ``sources/``, through the same checks ``verify`` runs on
pairings. A version whose record or recipe needs a newer reader is
reported as newer and not checked, as a newer ``pairing.json`` is; a
recipe input whose version needs a newer reader leaves the version not
fully checked (spec 0038 criterion 10), as it does a pairing.
Anything under ``models/@NAMESPACE/`` that is no valid id or ``v<N>``
directory (a ``v2 copy``, a loose file, a symlink) is a stray.

Every finding is drift: a version never changes. The one exception is
an OS metadata file (``.DS_Store``, ``Thumbs.db``, ``._*``) a file
browser left inside a version or loose under ``@``: it is a note. Read-only: never
fetches, never writes, the manifest included.
"""

from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path

from llm_preserver.coverage import ShardSet, shard_sets_of
from llm_preserver.pairings.inputs import RecordBook
from llm_preserver.produced.ids import ProducedId
from llm_preserver.produced.index import IndexedVersion, scan_recipes
from llm_preserver.produced.recipe import RecipeInput
from llm_preserver.produced.stored_copies import stored_copies
from llm_preserver.produced.walk import produced_metadata, produced_strays
from llm_preserver.records import ModelRecord
from llm_preserver.render import clean_text
from llm_preserver.sources.errors import SourceEnvError
from llm_preserver.sources.models import SourcesFile
from llm_preserver.sources.store import read_sources
from llm_preserver.verify.files import _check_recorded_files
from llm_preserver.verify.models import Problem, ProgressEvents
from llm_preserver.verify.pairings import commit_problem, file_problem
from llm_preserver.verify.produced_files import (
    manifest_problems,
    os_metadata_notes,
    recipe_problems,
    unrecorded_problems,
)
from llm_preserver.verify.produced_refs import check_produced_ref
from llm_preserver.verify.produced_stored import stored_problems


@dataclass
class VersionCheck:
    """One produced version's outcome.

    Attributes:
        id: The produced id, ``@NAMESPACE/NAME``.
        version: Its ``N``.
        path: Its directory.
        problems: What failed, each naming the file, input or commit;
            empty when intact.
        newer: True when its record or recipe needs a newer reader
            (reported, not checked).
        unchecked: What could not be checked: the tool commit (git
            missing or timed out), or an input whose version needs a
            newer reader; empty when every check ran.
        notes: Information that is not a problem: a replaced input
            whose pinned bytes a superseded copy still holds, or an OS
            metadata file a file browser left inside the version.
        shard_sets: The version's sharded weight sets and what each
            lacks (spec 0041); advisory, never a problem.
        record: The version's record, or None when it (or the recipe)
            could not be read.
    """

    id: str
    version: int
    path: Path
    problems: list[Problem] = field(default_factory=list)
    newer: bool = False
    unchecked: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    shard_sets: list[ShardSet] = field(default_factory=list)
    record: ModelRecord | None = field(default=None, repr=False)


@dataclass
class ProducedReport:
    """The produced half of a verify run.

    Attributes:
        versions: One check per version directory, by id then ``N``.
        strays: Paths under ``models/`` inside an ``@`` namespace that
            are no valid id or version directory; each is drift.
        metadata: OS metadata files (``.DS_Store``, ``Thumbs.db``,
            ``._*``) loose at the namespace or id level, relative to
            ``models/``; noted, not drift.
    """

    versions: list[VersionCheck] = field(default_factory=list)
    strays: list[str] = field(default_factory=list)
    metadata: list[str] = field(default_factory=list)


def verify_produced(
    root: Path,
    *,
    produced_id: ProducedId | None = None,
    quick: bool = False,
    events: ProgressEvents | None = None,
    on_version: Callable[[VersionCheck], None] | None = None,
) -> ProducedReport:
    """Check every produced version (or ``produced_id``'s), offline.

    Args:
        root: The archive root.
        produced_id: Check only this id's versions (``--repo``).
        quick: Check outputs and stored aux copies by existence and size
            only; the recipe, configs and manifest are still hashed
            (they are small).
        events: Optional live-progress hooks for output and stored-copy
            hashing.
        on_version: Called with each version's outcome as it completes,
            unreadable ones first.

    Returns:
        One check per version directory, and the strays.

    Raises:
        SourceArchiveError: ``sources.json`` cannot be read or needs a
            newer reader (exit 1).
    """
    root = root.absolute()  # git runs from '/', so every path it gets is absolute
    hooks = events if events is not None else ProgressEvents()
    index = scan_recipes(root, produced_id)
    report = ProducedReport()
    declared = read_sources(root) if index.versions else SourcesFile()
    book = RecordBook(root)
    checks: list[VersionCheck] = []
    for entry in index.unreadable:
        check = VersionCheck(str(entry.produced_id), entry.version, entry.path, newer=entry.newer)
        if not entry.newer:
            check.problems.append(Problem(_clean(entry.error)))
        checks.append(check)
        if on_version is not None:
            on_version(check)
    for indexed in index.versions:
        check = _check(root, indexed, declared, book, quick, hooks)
        checks.append(check)
        if on_version is not None:
            on_version(check)
    report.versions = sorted(checks, key=lambda check: (check.id, check.version))
    report.strays = [_clean(stray) for stray in produced_strays(root, produced_id)]
    report.metadata = [_clean(found) for found in produced_metadata(root, produced_id)]
    return report


def _check(
    root: Path,
    entry: IndexedVersion,
    declared: SourcesFile,
    book: RecordBook,
    quick: bool,
    events: ProgressEvents,
) -> VersionCheck:
    check = VersionCheck(str(entry.produced_id), entry.version, entry.path, record=entry.record)
    if events.on_model_start is not None:
        files = [item for artifact in entry.record.artifacts for item in artifact.files]
        copies = stored_copies(entry.recipe)
        label = f"{entry.produced_id} v{entry.version}"
        size = sum(item.size or 0 for item in files) + sum(copy.size for copy in copies)
        events.on_model_start(label, len(files) + len(copies), size)
    problems, unhashed, _, _ = _check_recorded_files(entry.path, entry.record, quick, events)
    check.problems += [Problem.in_file(problem.path, problem.detail) for problem in problems]
    check.problems += [Problem.in_file(rel, "recorded without a SHA-256") for rel in unhashed]
    check.problems += stored_problems(entry, quick, events)
    check.problems += recipe_problems(entry)
    check.problems += manifest_problems(entry)
    check.problems += unrecorded_problems(entry)
    check.notes += os_metadata_notes(entry)
    check.shard_sets = shard_sets_of(entry.record, entry.path)
    for item in entry.recipe.inputs:
        _check_input(root, item, book, check)
    tool = entry.recipe.tool
    try:
        detail = commit_problem(root, tool, declared)
    except SourceEnvError as exc:
        check.unchecked.append(f"tool commit {tool.pin} not checked: {exc}")
    else:
        if detail is not None:
            check.problems.append(Problem(f"tool commit {tool.pin} of {tool.target}: {detail}"))
    check.problems = [replace(problem, detail=_clean(problem.detail)) for problem in check.problems]
    check.unchecked = [_clean(text) for text in check.unchecked]
    check.notes = [_clean(text) for text in check.notes]
    return check


def _check_input(root: Path, item: RecipeInput, book: RecordBook, check: VersionCheck) -> None:
    """Is the input's pinned file (and, for a produced input, its version) still archived?"""
    ref = item.file
    named = f"input {ref.target}"
    if item.version is None:
        detail, kept_as = file_problem(ref, book, pinned_by="the recipe")
        if detail is not None:
            check.problems.append(Problem(f"{named}: {detail}", ref.target))
        elif kept_as is not None:
            check.notes.append(
                f"{named} was replaced; the pinned bytes are kept as superseded copy {kept_as}"
            )
        return
    outcome = check_produced_ref(root, ref, item.version, named, "the recipe")
    check.problems += [Problem(text, ref.target) for text in outcome.problems]
    # An input whose version needs a newer reader was not checked: the
    # version is not fully checked (exit 3), never intact (spec 0038 10).
    held = check.unchecked if outcome.newer else check.notes
    held += outcome.notes


def _clean(text: str) -> str:
    return clean_text(text, single_line=True)
