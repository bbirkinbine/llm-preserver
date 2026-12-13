"""The input models' license files a new version copies (spec 0038 criteria 3, 13).

A hub input contributes every current (not superseded) file of its
model's record whose name admit takes as license material
(:func:`llm_preserver.license_stems.is_license_file`: a license stem,
or one followed by ``-`` or ``_``, as in ``LICENSE-MODEL``), from every
artifact, read from the model directory and hashed through the
late-bound :func:`llm_preserver.hashing.sha256_of`. A hash that differs
from the record's, or a listed file missing on disk, is a code-5
problem naming the file, with ``verify --repo OWNER/REPO`` as the next
step. A record entry with no SHA-256 is copied all the same; its hash
is the one taken here, and :attr:`LicenseCopies.unhashed` lets the CLI
say it could not be checked against the record.

A produced input contributes every entry of its version's recipe
``license_files``, read from that version at its ``stored_as`` and
checked against the entry's SHA-256 (missing or changed: code 5, next
``verify --repo @NAMESPACE/NAME``), marked ``via`` the version.

Destinations are resolved by :func:`.license_paths.resolve_copies`. The
copies themselves are written by staging (:mod:`.stage_files`), which
hashes each staged copy again and refuses one that changed meanwhile.
"""

import stat
from dataclasses import dataclass, field
from pathlib import Path

from llm_preserver.envelope import NextCommand
from llm_preserver.license_stems import is_license_file
from llm_preserver.pairings.inputs import RecordBook
from llm_preserver.pairings.problems import Findings

from .checked_input import CheckedInput
from .license_paths import Candidate, resolve_copies
from .recipe import LICENSES_DIRNAME, RECIPE_DIRNAME, RecipeLicenseFile
from .recipe_checks import StoredSource, steady_hash


@dataclass(frozen=True)
class LicenseCopies:
    """What :func:`collect_license_copies` found.

    Attributes:
        entries: The recipe's ``license_files``, one per distinct route.
        sources: The files to copy, one per ``stored_as``, each with
            the SHA-256 taken here.
        without: The input models (hub ids, or ``@NAMESPACE/NAME/v<N>``
            for a produced input) with no license file to copy.
        unhashed: The direct copies whose record entry holds no SHA-256.
    """

    entries: list[RecipeLicenseFile] = field(default_factory=list)
    sources: list[StoredSource] = field(default_factory=list)
    without: list[str] = field(default_factory=list)
    unhashed: list[RecipeLicenseFile] = field(default_factory=list)


def collect_license_copies(
    inputs: list[CheckedInput], book: RecordBook, findings: Findings
) -> LicenseCopies:
    """Every license file the inputs carry, checked; problems are collected.

    Args:
        inputs: The inputs that passed their checks.
        book: The run's records (already read by the input checks).
        findings: Where problems and their ``verify`` next steps go.

    Returns:
        The copies to make and the inputs without any.
    """
    candidates: list[Candidate] = []
    without: list[str] = []
    unhashed: set[tuple[str, str]] = set()
    seen: set[str] = set()
    for found in inputs:
        home = found.version.target if found.version is not None else found.model_id
        if home is None or home in seen:
            continue
        seen.add(home)
        before = len(findings.problems)
        if found.version_dir is not None:
            got = _carried(found, home, found.version_dir, findings)
            scope = home.rsplit("/", 1)[0]
        else:
            got = _direct(home, book, findings, unhashed)
            scope = home
        if got is None:
            without.append(home)
        candidates += got or []
        if len(findings.problems) > before:
            findings.next_steps.append(_verify_step(scope, book.root))
    entries, sources = resolve_copies(candidates)
    return LicenseCopies(
        entries=entries,
        sources=sources,
        without=without,
        unhashed=[e for e in entries if e.via is None and (e.model_id, e.source_path) in unhashed],
    )


def _direct(
    model_id: str, book: RecordBook, findings: Findings, unhashed: set[tuple[str, str]]
) -> list[Candidate] | None:
    """A hub model's current license files; None when its record lists none."""
    record = book.get(model_id)
    if record is None:
        return []
    listed = [
        entry
        for artifact in record.artifacts
        for entry in artifact.files
        if not entry.is_superseded and is_license_file(entry.path)
    ]
    if not listed:
        return None
    owner, _, repo = model_id.partition("/")
    model_dir = book.model_dir(model_id)
    candidates: list[Candidate] = []
    for entry in listed:
        label = f"license file {model_id}/{entry.path}"
        hashed = _hash_archived(model_dir / entry.path, label, findings)
        if hashed is None:
            continue
        digest, size = hashed
        if entry.sha256 is None:
            unhashed.add((model_id, entry.path))
        elif digest != entry.sha256.lower():
            findings.add(5, label, f"hashes to {digest}, but its record holds {entry.sha256}")
            continue
        wanted = f"{RECIPE_DIRNAME}/{LICENSES_DIRNAME}/{owner}--{repo}/{entry.path}"
        candidates.append(
            Candidate(
                carried=False,
                model_id=model_id,
                source_path=entry.path,
                sha256=digest,
                size=size,
                via=None,
                wanted=wanted,
                local=model_dir / entry.path,
                label=label,
            )
        )
    return candidates


def _carried(
    found: CheckedInput, home: str, version_dir: Path, findings: Findings
) -> list[Candidate] | None:
    """A produced input's license copies, marked ``via`` it; None when its recipe lists none."""
    if not found.license_files:
        return None
    candidates: list[Candidate] = []
    for item in found.license_files:
        label = f"license file {home}/{item.stored_as}"
        local = version_dir / item.stored_as
        hashed = _hash_archived(local, label, findings)
        if hashed is None:
            continue
        digest, size = hashed
        if digest != item.sha256.lower():
            findings.add(5, label, f"hashes to {digest}, but {home}'s recipe pins {item.sha256}")
            continue
        candidates.append(
            Candidate(
                carried=True,
                model_id=item.model_id,
                source_path=item.source_path,
                sha256=digest,
                size=size,
                via=home,
                wanted=item.stored_as,
                local=local,
                label=label,
            )
        )
    return candidates


def _hash_archived(path: Path, label: str, findings: Findings) -> tuple[str, int] | None:
    """``(sha256, size)`` of an archived regular file; None (a code-5 problem) otherwise.

    The size is the same before and after the hash (:func:`.recipe_checks.steady_hash`).
    """
    try:
        if not stat.S_ISREG(path.lstat().st_mode):
            findings.add(5, label, f"{path} is not a regular file")
            return None
        return steady_hash(path, label, findings)
    except FileNotFoundError:
        findings.add(5, label, f"listed, but {path} is missing")
    except OSError as exc:
        findings.add(5, label, f"cannot read {path}: {exc.strerror or exc}")
    return None


def _verify_step(scope: str, root: Path) -> NextCommand:
    """``verify --repo SCOPE ARCHIVE``: what reports the damage in full."""
    return NextCommand(
        argv=["llm-preserver", "verify", "--repo", scope, str(root)],
        why=f"a license file of {scope} is missing or no longer matches; verify reports "
        "what is damaged",
    )
