"""The pairings half of ``verify`` (spec 0033 criteria 8, 10).

For every pairing directory: ``pairing.json`` must parse (one that
needs a newer reader is reported as newer and not checked, never as a
problem; spec 0034 criterion 7); each pinned engine and dependency commit must still resolve
in its declared bare repo under ``sources/``; each referenced model
file must still be in its model's record with the SHA-256 the pairing
pins (compared ignoring case), and on disk at its path with the
recorded size (``lstat``: a symlink is not the file). Only
``pairing.json`` is read: the ``pair test`` results in a pairing's
``tests/`` (spec 0035) are evidence, not hashed archive content, so
``verify`` ignores them, readable or not, and never derives ``proven``.
A pairing whose pin closure is incomplete is marked, never failed.

After ``pull --replace`` of a paired file (spec 0027) the path holds
other bytes; the pairing is still intact when a superseded copy in the
same record holds the pinned SHA-256 and is on disk with its size, and
the check names that copy in a note (pass 3a review, decision 2).

A produced version's file (spec 0037 criterion 9) is checked as a
recipe input of one is (:mod:`llm_preserver.verify.produced_refs`): the
version must exist, its recipe must still hash to the pinned SHA-256,
and the file must be in its record with the pinned SHA-256. A version
needing a newer reader leaves the pairing not fully checked (its reason
in ``unchecked``, so ``verify`` exits 3), as a commit git cannot check
does; it is never a problem. Its recipe is re-hashed (it is small); no
payload is.

A shard set the pairing names only in part is stated, never judged (spec
0042); counting a set reads one payload header or index.

The checks read records, ``lstat`` files, and ask git whether a commit
object exists; none hashes payload bytes, so ``--quick`` keeps them
all. ``sources.json`` is read only when a pairing in scope is readable,
so ``--repo`` on a model with no pairings never touches it. Read-only:
never fetches, never writes.
"""

import stat
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from llm_preserver.pairings.closure import closure_incomplete, entry_for
from llm_preserver.pairings.index import IndexedPairing, UnreadablePairing, scan_pairings
from llm_preserver.pairings.inputs import RecordBook, find_file_entry, recorded_sha256s
from llm_preserver.pairings.partly_paired import PartlyPaired, ShardSetBook, partly_paired_sets
from llm_preserver.records import FileEntry
from llm_preserver.references import Reference, split_model_file_target
from llm_preserver.render import clean_text
from llm_preserver.sources.add import is_bare_repo
from llm_preserver.sources.errors import SourceEnvError, SourceError
from llm_preserver.sources.models import SourcesFile
from llm_preserver.sources.pin_refs import has_commit
from llm_preserver.sources.repo_config import require_tool_config
from llm_preserver.sources.store import read_sources, require_real_dirs
from llm_preserver.verify.models import Problem
from llm_preserver.verify.produced_refs import check_produced_ref


@dataclass
class PairingCheck:
    """One pairing directory's outcome.

    Attributes:
        model_id: The model id it is filed under.
        id: Its directory name.
        path: Its directory.
        problems: What failed, each naming the commit or file; empty
            when intact.
        newer: True when it needs a newer reader than this tool
            (reported, not checked).
        closure_incomplete: True when an engine or dependency pin lacks
            its complete submodule closure (information, not a problem).
        unchecked: Why a commit or file could not be checked (git
            missing or timed out; a produced file whose version needs a
            newer reader); empty when every check ran.
        notes: Information that is not a problem: a replaced file whose
            pinned bytes a superseded copy still holds, naming the copy.
        partly_paired: The shard sets it names only in part (information,
            spec 0042); None when ``pairing.json`` was not read.
    """

    model_id: str
    id: str
    path: Path
    problems: list[Problem] = field(default_factory=list)
    newer: bool = False
    closure_incomplete: bool = False
    unchecked: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    partly_paired: PartlyPaired | None = None


@dataclass
class PairingsReport:
    """The pairings half of a verify run.

    Attributes:
        pairings: One check per pairing directory, in walk order.
    """

    pairings: list[PairingCheck] = field(default_factory=list)


def verify_pairings(
    root: Path,
    *,
    model_id: str | None = None,
    on_pairing: Callable[[PairingCheck], None] | None = None,
) -> PairingsReport:
    """Check every pairing (or those filed under ``model_id``), offline.

    Args:
        root: The archive root.
        model_id: Check only pairings keyed by this model (``--repo``).
        on_pairing: Called with each pairing's outcome as it completes.

    Returns:
        One check per pairing directory.

    Raises:
        SourceArchiveError: ``pairings/`` is a symlink, or
            ``sources.json`` cannot be read or needs a newer reader
            (exit 1).
    """
    root = root.absolute()  # git runs from '/', so every path it gets is absolute
    wanted = None if model_id is None else model_id.casefold()
    in_scope = [
        entry
        for entry in scan_pairings(root).scanned
        if wanted is None or entry.model_id.casefold() == wanted
    ]
    report = PairingsReport()
    if not in_scope:
        return report
    readable = any(isinstance(entry, IndexedPairing) for entry in in_scope)
    declared = read_sources(root) if readable else SourcesFile()
    book = RecordBook(root)
    shard_sets = ShardSetBook(root, book)
    for entry in in_scope:
        if isinstance(entry, UnreadablePairing):
            check = PairingCheck(entry.model_id, entry.id, entry.path, newer=entry.newer)
            if not entry.newer:
                check.problems.append(Problem(_clean(entry.error)))
        else:
            check = _check(root, entry, declared, book)
            targets = [paired.ref.target for paired in entry.pairing.files]
            check.partly_paired = partly_paired_sets(targets, shard_sets)
        report.pairings.append(check)
        if on_pairing is not None:
            on_pairing(check)
    return report


def _check(
    root: Path, entry: IndexedPairing, declared: SourcesFile, book: RecordBook
) -> PairingCheck:
    pairing = entry.pairing
    check = PairingCheck(
        entry.model_id,
        entry.id,
        entry.path,
        closure_incomplete=closure_incomplete(declared, [pairing.engine, *pairing.depends]),
    )
    commits = [("engine", pairing.engine)] + [("dependency", ref) for ref in pairing.depends]
    for label, ref in commits:
        try:
            detail = commit_problem(root, ref, declared)
        except SourceEnvError as exc:
            check.unchecked.append(_clean(f"{label} commit {ref.pin} not checked: {exc}"))
            continue
        if detail is not None:
            said = _clean(f"{label} commit {ref.pin} of {ref.target}: {detail}")
            check.problems.append(Problem(said))
    for paired in pairing.files:
        named = f"{paired.role} file {paired.ref.target}"
        if paired.version is not None:  # a produced version's file (spec 0037 criterion 9)
            outcome = check_produced_ref(root, paired.ref, paired.version, named, "the pairing")
            check.problems += [
                Problem(_clean(text), paired.ref.target) for text in outcome.problems
            ]
            # A version needing a newer reader was not checked: the pairing
            # is not fully checked (exit 3), never intact (review round 2).
            held = check.unchecked if outcome.newer else check.notes
            held += [_clean(text) for text in outcome.notes]
            continue
        detail, kept_as = file_problem(paired.ref, book)
        if detail is not None:
            check.problems.append(Problem(_clean(f"{named}: {detail}"), paired.ref.target))
        elif kept_as is not None:
            check.notes.append(
                _clean(
                    f"{named} was replaced; the pinned bytes are kept as superseded copy {kept_as}"
                )
            )
    return check


def commit_problem(root: Path, ref: Reference, declared: SourcesFile) -> str | None:
    """Why ``ref``'s commit does not resolve in ``sources/``, or None.

    Raises:
        SourceEnvError: git is missing, too old, or timed out.
    """
    source = entry_for(declared, ref.target)
    if source is None:
        return "not a declared source in sources.json"
    repo = root / source.path
    try:
        require_real_dirs(root, repo)
        if not is_bare_repo(repo):
            return f"the bare repo at {repo} is missing"
        require_tool_config(repo)
    except SourceEnvError:
        raise
    except SourceError as exc:
        return str(exc)
    if not has_commit(repo, ref.pin):
        return "the commit is not in the archived repo"
    return None


def file_problem(
    ref: Reference, book: RecordBook, *, pinned_by: str = "the pairing"
) -> tuple[str | None, str | None]:
    """Why ``ref``'s file is not archived as pinned, and the superseded copy kept instead.

    Args:
        ref: The pinned ``model-file`` reference.
        book: The archive's records.
        pinned_by: What pins it, as a message names it ("the pairing",
            "the recipe").

    Returns:
        ``(problem, None)`` when the pinned bytes are not archived on
        disk; ``(None, path)`` when the pinned path was replaced and the
        superseded copy at ``path`` holds the pinned bytes; ``(None,
        None)`` when the file is intact at its path.
    """
    model_id, path = split_model_file_target(ref.target)
    record = book.get(model_id)
    if record is None:
        return book.errors.get(model_id, "not an archived model"), None
    entry = find_file_entry(record, path)
    if entry is None:
        return f"no longer in the record of {model_id}", None
    model_dir = book.model_dir(model_id)
    if (entry.sha256 or "").lower() == ref.pin:
        return not_on_disk(model_dir, entry), None
    held = f"the record holds SHA-256 {entry.sha256 or 'none'}, {pinned_by} pins {ref.pin}"
    copies = [
        copy
        for copy_path, sha256 in recorded_sha256s(record).items()
        if sha256 == ref.pin
        and (copy := find_file_entry(record, copy_path)) is not None
        and copy.is_superseded
    ]
    if not copies:
        return held, None
    for copy in copies:
        if not_on_disk(model_dir, copy) is None:
            return None, copy.path
    missing = not_on_disk(model_dir, copies[0])
    return f"{held}; its superseded copy holds the pinned bytes, but {missing}", None


def not_on_disk(model_dir: Path, entry: FileEntry) -> str | None:
    """Why ``entry`` is not a regular file at its path with its recorded size, or None.

    ``lstat``, never ``stat``: a symlink at the path is not the
    archived file. No bytes are read.
    """
    try:
        found = (model_dir / entry.path).lstat()
    except FileNotFoundError:
        return f"{entry.path} is not on disk"
    except OSError as exc:
        return f"cannot stat {entry.path}: {exc.strerror}"
    if not stat.S_ISREG(found.st_mode):
        return f"{entry.path} on disk is not a regular file"
    if entry.size is not None and found.st_size != entry.size:
        return f"{entry.path} is {found.st_size} bytes on disk, the record says {entry.size}"
    return None


def _clean(text: str) -> str:
    return clean_text(text, single_line=True)
