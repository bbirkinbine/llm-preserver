"""``sources list``: what is declared and kept, read offline (criterion 4).

Reads ``sources.json`` (through the lenient reader, so a newer file this
tool may read lists too; spec 0034 criterion 7) and the bare repos on
disk and never runs a git network command. Sizes are the regular files under each repo, walked
without following symlinks, so the figure is what the archive holds.
It also names every ``sources/<host>/<owner>/<repo>.git`` directory that
``sources.json`` does not declare (an ``add`` interrupted mid-fetch
leaves one), and never deletes it.
"""

import os
import stat
from dataclasses import dataclass, field
from pathlib import Path

from llm_preserver.archive_marker import ArchiveError, require_readable_archive
from llm_preserver.sources.errors import SourceArchiveError
from llm_preserver.sources.models import SourceEntry
from llm_preserver.sources.store import read_sources, require_real_dirs, sources_root
from llm_preserver.sources.urls import key_from_layout_path


@dataclass
class ListedSource:
    """One declared repo, as ``sources list`` reports it.

    Attributes:
        url: The declared URL.
        path: The bare repo's absolute path.
        added_at: ISO-8601 UTC in the ``Z`` form, as every timestamp
            in the envelope (pins included) is written.
        last_synced_at: ISO-8601 UTC (``Z``), or None if never synced.
        last_sync_failure: The recorded failed sync as ``{at, error,
            exit_code}`` (``at`` in the ``Z`` form), or None.
        sync_failed_at: The failure's ``at`` when it is newer than the
            last success (spec 0034 criterion 3), else None. Not part
            of the envelope: ``last_sync_failure`` carries it.
        size_bytes: Regular-file bytes under the repo (0 when missing).
        pins: The repo's pins as ``sources.json`` stores them.
    """

    url: str
    path: str
    added_at: str
    last_synced_at: str | None
    size_bytes: int
    pins: list[dict[str, object]] = field(default_factory=list)
    last_sync_failure: dict[str, object] | None = None
    sync_failed_at: str | None = None

    def to_dict(self) -> dict[str, object]:
        """The envelope's per-source fields."""
        return {
            "url": self.url,
            "path": self.path,
            "added_at": self.added_at,
            "last_synced_at": self.last_synced_at,
            "last_sync_failure": self.last_sync_failure,
            "size_bytes": self.size_bytes,
            "pins": self.pins,
        }


@dataclass
class ListResult:
    """Every declared repo, and the repo directories nothing declares.

    Attributes:
        sources: The declared repos, in declaration order.
        undeclared: Absolute paths of ``*.git`` directories under
            ``sources/<host>/<owner>/`` missing from ``sources.json``,
            sorted.
    """

    sources: list[ListedSource]
    undeclared: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, object]:
        """The envelope's ``data``."""
        return {
            "sources": [source.to_dict() for source in self.sources],
            "undeclared": list(self.undeclared),
        }


def list_sources(root: Path) -> ListResult:
    """Report each declared repo with its size and pins, offline.

    Raises:
        SourceArchiveError: The archive fails the read gate,
            ``sources.json`` cannot be read or is newer, or a directory
            under ``sources/`` is a symlink (exit 1).
    """
    root = root.absolute()
    try:
        require_readable_archive(root)
    except ArchiveError as exc:
        raise SourceArchiveError(str(exc)) from exc
    entries = read_sources(root).sources
    declared = {entry.path for entry in entries}
    return ListResult(
        sources=[listed_source(root, entry) for entry in entries],
        undeclared=undeclared_repo_dirs(root, declared),
    )


def undeclared_repo_dirs(root: Path, declared: set[str]) -> list[str]:
    """``sources/<host>/<owner>/<name>.git`` directories not in ``declared``.

    Walks real directories only (a symlink is neither followed nor
    reported) and reads nothing inside a repo.

    Args:
        root: The archive root (absolute).
        declared: The archive-relative ``path`` of every declared entry.

    Returns:
        Absolute paths, sorted.
    """
    base = sources_root(root)
    found: list[str] = []
    for host in _real_subdirs(base):
        for owner in _real_subdirs(host):
            for repo in _real_subdirs(owner):
                relative = repo.relative_to(root).as_posix()
                if repo.name.endswith(".git") and relative not in declared:
                    found.append(str(repo))
    return sorted(found)


def _real_subdirs(directory: Path) -> list[Path]:
    if directory.is_symlink() or not directory.is_dir():
        return []
    with os.scandir(directory) as entries:
        return [Path(entry.path) for entry in entries if entry.is_dir(follow_symlinks=False)]


def listed_source(root: Path, entry: SourceEntry) -> ListedSource:
    """One declared repo with its size, as ``sources list`` reports it.

    Args:
        root: The archive root (absolute).
        entry: The repo's ``sources.json`` entry.

    Returns:
        The listing; ``size_bytes`` is 0 when the repo is missing, not
        a directory, or not at a layout path (never walked).

    Raises:
        SourceArchiveError: A directory from ``sources/`` to the repo
            is a symlink (exit 1).
    """
    repo = root / entry.path
    # A hand-edited path that is not the layout shape is never walked:
    # it could point anywhere on the host.
    size = 0
    if key_from_layout_path(entry.path) is not None:
        require_real_dirs(root, repo)
        size = _tree_bytes(repo)
    # One serializer for every timestamp, so the entry's own and its
    # pins' are all written in the same ``...Z`` form.
    stamps = entry.model_dump(
        mode="json", include={"added_at", "last_synced_at", "last_sync_failure"}
    )
    stored = stamps["last_sync_failure"]
    failure = stored if isinstance(stored, dict) else None
    failed = failure is not None and entry.failed_since_success() is not None
    return ListedSource(
        url=entry.url,
        path=str(repo.absolute()),
        added_at=str(stamps["added_at"]),
        last_synced_at=None if stamps["last_synced_at"] is None else str(stamps["last_synced_at"]),
        size_bytes=size,
        pins=[pin.model_dump(mode="json") for pin in entry.pins],
        last_sync_failure=failure,
        sync_failed_at=str(failure["at"]) if failed and failure is not None else None,
    )


def _tree_bytes(repo: Path) -> int:
    """Bytes of the regular files under ``repo``; symlinks are not followed."""
    if repo.is_symlink() or not repo.is_dir():
        return 0
    total = 0
    for dirpath, _dirnames, filenames in os.walk(repo, followlinks=False):
        for name in filenames:
            try:
                info = (Path(dirpath) / name).lstat()
            except OSError:
                continue
            if stat.S_ISREG(info.st_mode):
                total += info.st_size
    return total
