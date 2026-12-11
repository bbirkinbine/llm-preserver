"""Reading ``--file`` and ``--depends`` (spec 0033 criteria 1-3, plan read-back).

``--file PATH:ROLE`` splits at the *last* ``:`` (a path may hold one);
``--depends URL@SHA`` splits at the *last* ``@`` (a source URL never
holds one). A ``PATH`` names a file of the paired model when that
model's record holds it; otherwise ``OWNER/REPO/PATH`` names a file of
the companion model ``OWNER/REPO``. A path both readings resolve is
refused as ambiguous: GGUF repos use subdirectories, so a path inside
the model can look like a companion's.
"""

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import cast

from pydantic import ValidationError

from llm_preserver.layout import model_dir_for
from llm_preserver.records import ID_COMPONENT_RE, FileEntry, ModelRecord, load_record
from llm_preserver.render import clean_text

from .models import ROLES, Role

logger = logging.getLogger(__name__)


def split_file_arg(text: str) -> tuple[str, Role]:
    """Split ``PATH:ROLE`` at its last ``:``.

    Raises:
        ValueError: No ``:``, an empty path, or a role outside
            criterion 2's list.
    """
    path, sep, role = text.rpartition(":")
    if not sep or not path:
        raise ValueError(f"--file takes PATH:ROLE with a role from {', '.join(ROLES)}")
    if role not in ROLES:
        shown = clean_text(role, single_line=True)
        raise ValueError(f"unknown role {shown!r}; use one of {', '.join(ROLES)}")
    return path, cast(Role, role)  # checked against ROLES just above


def split_depends_arg(text: str) -> tuple[str, str]:
    """Split ``URL@SHA`` at its last ``@``.

    Raises:
        ValueError: No ``@``, or an empty URL or SHA.
    """
    url, sep, sha = text.rpartition("@")
    if not sep or not url or not sha:
        raise ValueError("--depends takes URL@SHA (a declared source URL and a full commit SHA)")
    return url, sha


@dataclass(frozen=True)
class ResolvedFile:
    """A ``--file`` resolved to an archived file.

    Attributes:
        text: The argument as given (for problem reports).
        role: Its role.
        model_id: The model whose record holds it.
        path: Its path inside that model's directory.
        entry: The record's entry for it.
        model_dir: That model's directory.
        record_schema_version: The record's ``record_schema_version``.
    """

    text: str
    role: Role
    model_id: str
    path: str
    entry: FileEntry
    model_dir: Path
    record_schema_version: int

    @property
    def target(self) -> str:
        """The ``model-file`` reference target, ``<owner>/<repo>/<path>``."""
        return f"{self.model_id}/{self.path}"


class RecordBook:
    """Model records, each read at most once per run."""

    def __init__(self, root: Path) -> None:
        """Read records under ``root``.

        Args:
            root: The archive root.
        """
        self.root = root
        self._records: dict[str, ModelRecord | None] = {}
        self.errors: dict[str, str] = {}

    def get(self, model_id: str) -> ModelRecord | None:
        """``model_id``'s record, or None when it is not archived or unreadable.

        Why a record could not be read is kept in :attr:`errors`.
        """
        if model_id not in self._records:
            self._records[model_id] = self._load(model_id)
        return self._records[model_id]

    def model_dir(self, model_id: str) -> Path:
        """``models/<owner>/<repo>`` (``model_id`` already validated)."""
        return model_dir_for(self.root, model_id)

    def _load(self, model_id: str) -> ModelRecord | None:
        try:
            directory = model_dir_for(self.root, model_id)
        except ValueError as exc:
            self.errors[model_id] = str(exc)
            return None
        if directory.is_symlink() or not directory.is_dir():
            self.errors[model_id] = "not an archived model"
            return None
        archived = _archived_spelling(directory)
        if archived != model_id:
            self.errors[model_id] = f"the archive spells it {archived}; use that spelling"
            return None
        try:
            return load_record(directory)
        except FileNotFoundError:
            self.errors[model_id] = "its directory has no model-record.json"
        except (OSError, ValueError, ValidationError) as exc:
            logger.warning("cannot read the record of %s: %s", model_id, exc)
            self.errors[model_id] = "its model-record.json cannot be read"
        return None


def _archived_spelling(directory: Path) -> str:
    """``owner/repo`` as the directory entries spell it on disk.

    A case-insensitive filesystem opens ``ACME/Tiny`` as ``acme/tiny``; a
    pairing must store the spelling every host resolves.
    """
    parts = []
    for entry in (directory.parent, directory):
        names = {child.name.casefold(): child.name for child in entry.parent.iterdir()}
        parts.append(names.get(entry.name.casefold(), entry.name))
    return "/".join(parts)


def find_file_entry(record: ModelRecord, path: str) -> FileEntry | None:
    """The record's entry for ``path``, or None."""
    for artifact in record.artifacts:
        for entry in artifact.files:
            if entry.path == path:
                return entry
    return None


def recorded_sha256s(record: ModelRecord) -> dict[str, str]:
    """Each recorded path's SHA-256, lowercased, for the paths that have one.

    The one SHA lookup pairings use: ``remove``'s guard protects a file
    a pairing pins by these hashes, and ``verify`` finds a superseded
    copy holding a pinned SHA-256 through them. A record may store hex
    in either case; pins are lowercase.
    """
    return {
        entry.path: entry.sha256.lower()
        for artifact in record.artifacts
        for entry in artifact.files
        if entry.sha256 is not None
    }


def resolve_file(text: str, path: str, role: Role, own_id: str, book: RecordBook) -> ResolvedFile:
    """Resolve one ``--file`` path to an archived file.

    Raises:
        ValueError: Neither reading resolves, or both do (ambiguous).
    """
    own = _lookup(book, own_id, path, text, role)
    companion_id, companion = _companion(book, path, text, role)
    if own is not None and companion is not None:
        raise ValueError(
            f"ambiguous: {path} is a file of {own_id} and also names {companion_id}'s "
            f"{companion.path}; pair one of them on its own"
        )
    if own is not None:
        return own
    if companion is not None:
        return companion
    where = f"the record of {own_id}"
    if companion_id is not None:
        reason = book.errors.get(companion_id)
        where += f" or of {companion_id}" + (f" ({reason})" if reason else "")
    raise ValueError(f"no file at this path in {where}")


def _companion(
    book: RecordBook, path: str, text: str, role: Role
) -> tuple[str | None, ResolvedFile | None]:
    owner, _, rest = path.partition("/")
    repo, _, inner = rest.partition("/")
    if not inner or not ID_COMPONENT_RE.fullmatch(owner) or not ID_COMPONENT_RE.fullmatch(repo):
        return None, None
    companion_id = f"{owner}/{repo}"
    return companion_id, _lookup(book, companion_id, inner, text, role)


def _lookup(
    book: RecordBook, model_id: str, path: str, text: str, role: Role
) -> ResolvedFile | None:
    record = book.get(model_id)
    entry = find_file_entry(record, path) if record is not None else None
    if record is None or entry is None:
        return None
    return ResolvedFile(
        text=text,
        role=role,
        model_id=model_id,
        path=path,
        entry=entry,
        model_dir=book.model_dir(model_id),
        record_schema_version=record.record_schema_version,
    )
