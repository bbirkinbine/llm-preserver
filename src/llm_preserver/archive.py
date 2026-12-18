"""Archive-root operations: init skeleton, inventory walk.

Layout per ADR 0001: ``models/``, ``runtimes/``, ``manifests/`` under
an archive root identified by a versioned ``archive.json`` marker. The
marker itself and its read/write gates live in ``archive_marker``
(spec 0031) and are re-exported here.
"""

from dataclasses import dataclass, field
from pathlib import Path

from pydantic import ValidationError

from llm_preserver.archive_marker import (
    LAYOUT_VERSION,
    MARKER_FILENAME,
    SCHEMA_VERSION,
    SOURCES_MARKER_VERSION,
    ArchiveError,
    is_archive,
    require_archive,
    require_readable_archive,
    set_schema_version,
    write_marker,
)
from llm_preserver.records import (
    RECORD_FILENAME,
    RECORD_SCHEMA_VERSION,
    ModelRecord,
    load_record,
    peek_record_schema_version,
)

__all__ = [
    "LAYOUT_VERSION",
    "MARKER_FILENAME",
    "SCHEMA_VERSION",
    "SKELETON_DIRS",
    "ArchiveError",
    "ModelSummary",
    "init_archive",
    "inventory",
    "is_archive",
    "iter_model_dirs",
    "real_subdirs",
    "require_archive",
    "require_readable_archive",
    "set_schema_version",
    "summarize_model_dir",
    "summarize_record",
]

SKELETON_DIRS = ("models", "runtimes", "manifests")
PRODUCED_PREFIX = "@"
"""The first character of a produced id's namespace directory (spec 0036)."""


@dataclass
class ModelSummary:
    """Inventory summary for one model directory.

    Attributes:
        model_id: ``<creator>/<model>`` as laid out on disk.
        formats: Archived artifact formats, in record order.
        roles: The model's curator-assigned roles (first is primary);
            empty when no readable record exists.
        missing_record: True when the directory has no record file.
        record_error: True when the record file exists but cannot be
            parsed or validated.
        newer_record_schema: True when the record claims a
            ``record_schema_version`` newer than this tool — flagged,
            not refused, so read-only inspection stays useful.
        missing_license: True when the record carries no license.
        missing_checksums: True when any file entry lacks a SHA256.
        total_size: Sum of file sizes from record entries, in bytes.
            Never derived from the filesystem.
        base_model: The model this repo declares as its base, or None.
            What ADR 0003's layout no longer states structurally
            (spec 0017); ``status`` groups on it.
        record: The record the summary was built from, or None when it
            could not be read. Kept with ``model_dir`` so ``status`` can
            derive shard coverage (spec 0041) without loading every
            record twice; ``inventory`` itself opens no payload.
        model_dir: The directory holding the record, or None.
    """

    model_id: str
    formats: list[str] = field(default_factory=list)
    roles: list[str] = field(default_factory=list)
    missing_record: bool = False
    record_error: bool = False
    newer_record_schema: bool = False
    missing_license: bool = False
    missing_checksums: bool = False
    total_size: int = 0
    base_model: str | None = None
    record: ModelRecord | None = field(default=None, repr=False, compare=False)
    model_dir: Path | None = field(default=None, repr=False, compare=False)


def init_archive(path: Path, *, schema_version: int = SOURCES_MARKER_VERSION) -> None:
    """Initialize (or idempotently revisit) an archive at ``path``.

    Creates the skeleton (``models/``, ``runtimes/``, ``manifests/``)
    and a versioned ``archive.json`` marker, writing the marker last.
    Re-running on an existing archive changes nothing (it is a write,
    so it takes the strict write gate). A non-empty directory that is
    not an archive is refused untouched.

    Args:
        path: Archive root; created if it does not exist.
        schema_version: The marker a *new* archive gets: 3 by default,
            because a fresh archive holds no produced versions (spec
            0036 criterion 16 keeps those bytes unchanged). ``migrate
            --to`` passes :data:`LAYOUT_VERSION`, because its copy holds
            ``models/`` only (spec 0031 criterion 6a).

    Raises:
        ArchiveError: If the directory is non-empty but not an archive,
            or is an archive with a schema_version newer than this tool
            understands.
    """
    try:
        path.mkdir(parents=True, exist_ok=True)
        if is_archive(path):
            require_archive(path)
            for name in SKELETON_DIRS:
                (path / name).mkdir(exist_ok=True)
            return
        if any(path.iterdir()):
            raise ArchiveError(
                f"refusing to initialize: {path} is not empty and is not an existing archive"
            )
        for name in SKELETON_DIRS:
            (path / name).mkdir()
        write_marker(path, schema_version)
    except OSError as exc:
        raise ArchiveError(f"cannot initialize archive at {path}: {exc}") from exc


def summarize_record(model_id: str, record: ModelRecord, model_dir: Path) -> ModelSummary:
    """Build the summary for a model with a readable record."""
    files = [entry for artifact in record.artifacts for entry in artifact.files]
    return ModelSummary(
        model_id=model_id,
        formats=[artifact.format for artifact in record.artifacts],
        roles=list(record.roles),
        newer_record_schema=record.record_schema_version > RECORD_SCHEMA_VERSION,
        missing_license=record.license is None,
        # A superseded copy is kept history, not part of the live artifact
        # (spec 0027); its bytes still count toward total_size.
        missing_checksums=any(entry.sha256 is None for entry in files if not entry.is_superseded),
        total_size=sum(entry.size or 0 for entry in files),
        base_model=record.base_model,
        record=record,
        model_dir=model_dir,
    )


def summarize_model_dir(model_dir: Path, model_id: str) -> ModelSummary:
    """Build the summary for one directory holding a model record.

    A hub model's ``models/<creator>/<model>``, or a produced version's
    ``models/@NAMESPACE/NAME/v<N>`` (spec 0036), labelled ``model_id``.
    """
    if not (model_dir / RECORD_FILENAME).is_file():
        return ModelSummary(model_id=model_id, missing_record=True)
    try:
        record = load_record(model_dir)
    except (ValidationError, ValueError, OSError):
        # A record from a newer tool can fail validation on values this
        # version doesn't know; say so instead of just "unreadable".
        claimed = peek_record_schema_version(model_dir)
        return ModelSummary(
            model_id=model_id,
            record_error=True,
            newer_record_schema=claimed is not None and claimed > RECORD_SCHEMA_VERSION,
        )
    return summarize_record(model_id, record, model_dir)


def iter_model_dirs(root: Path) -> list[tuple[str, Path]]:
    """List ``(model_id, model_dir)`` for every model directory.

    The one defensive walk of ``models/`` — shared by ``inventory``
    and verify (spec 0009) so the symlink refusals cannot drift apart.
    A creator directory named ``@...`` holds produced versions (spec
    0036), not hub models, and is skipped: code that splits an id as
    ``<owner>/<repo>`` never sees one.

    Args:
        root: The archive root.

    Returns:
        One ``(<creator>/<model>, path)`` pair per model directory,
        sorted by model id.

    Raises:
        ArchiveError: If ``models/`` is a symlink (same refusal as for
            symlinked model directories — it could point anywhere on
            the host).
    """
    models_root = root / "models"
    if models_root.is_symlink():
        raise ArchiveError(f"{models_root} is a symlink; refusing to walk it")
    if not models_root.is_dir():
        return []
    return [
        (f"{creator_dir.name}/{model_dir.name}", model_dir)
        for creator_dir in sorted(real_subdirs(models_root))
        if not creator_dir.name.startswith(PRODUCED_PREFIX)
        for model_dir in sorted(real_subdirs(creator_dir))
    ]


def inventory(root: Path) -> list[ModelSummary]:
    """Walk ``models/`` and summarize every model directory.

    Reads only record files — payload files are never stat-ed or
    hashed. Model directories without a record, or with an unparseable
    one, are reported as incomplete/error rather than raised.

    Args:
        root: The archive root.

    Returns:
        One summary per model directory, sorted by model id.

    Raises:
        ArchiveError: If ``models/`` is a symlink (same refusal as for
            symlinked model directories — it could point anywhere on
            the host).
    """
    return [
        summarize_model_dir(model_dir, model_id) for model_id, model_dir in iter_model_dirs(root)
    ]


def real_subdirs(parent: Path) -> list[Path]:
    """List real (non-symlink) subdirectories of ``parent``.

    Symlinked "model directories" could point anywhere on the host, so
    the walk refuses to follow them.
    """
    return [p for p in parent.iterdir() if p.is_dir() and not p.is_symlink()]
