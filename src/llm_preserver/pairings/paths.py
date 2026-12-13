"""Where pairings live: ``pairings/<owner>/<repo>/<YYYY-MM-DD>-<engine>[-N]/``.

A pairing is filed by its primary file's model id (ADR 0003 ids), so a
model's pairings are found by the same id as the model. A produced id
files its pairings at ``pairings/@NAMESPACE/NAME/`` (spec 0037
criterion 1): the same two levels, so the version is not a directory
level and every marker-4 walk still finds them. ``<engine>`` is
the engine source repo's name; ``-N`` (``-2``, ``-3``, ...) keeps a
second pairing with different content on the same day and engine
distinct. Names are compared ignoring case, because the archive may sit
on a case-insensitive filesystem. Entries starting with ``.`` (the
``.tmp-<pid>`` directory a write is assembled in) are never pairings.
"""

from datetime import date
from pathlib import Path

from llm_preserver.archive import PRODUCED_PREFIX
from llm_preserver.layout import split_repo_id
from llm_preserver.produced.ids import ProducedId
from llm_preserver.sources.errors import SourceArchiveError

PAIRINGS_DIRNAME = "pairings"


def pairings_root(root: Path) -> Path:
    """The archive's ``pairings/`` directory."""
    return root / PAIRINGS_DIRNAME


def model_pairings_dir(root: Path, model_id: str) -> Path:
    """``pairings/<owner>/<repo>`` for ``model_id``; ``pairings/@NS/NAME`` for a produced id.

    Raises:
        ValueError: ``model_id`` is not ``<owner>/<repo>``, or starts
            with ``@`` and is not a valid ``@NAMESPACE/NAME``.
    """
    if model_id.startswith(PRODUCED_PREFIX):
        produced_id = ProducedId.parse(model_id)
        return pairings_root(root) / produced_id.namespace_dir / produced_id.name
    owner, repo = split_repo_id(model_id)
    return pairings_root(root) / owner / repo


def base_name(day: date, engine_repo: str) -> str:
    """``<YYYY-MM-DD>-<engine>``, the name before any ``-N``."""
    return f"{day.isoformat()}-{engine_repo}"


def next_free_name(base: str, taken: set[str]) -> str:
    """``base``, else ``base-2``, ``base-3``, ...: the first not in ``taken``.

    Args:
        base: The bare ``<date>-<engine>`` name.
        taken: Names already used, casefolded.
    """
    if base.casefold() not in taken:
        return base
    number = 2
    while f"{base}-{number}".casefold() in taken:
        number += 1
    return f"{base}-{number}"


def taken_names(home: Path) -> set[str]:
    """Every entry name under a model's pairings directory, casefolded."""
    if not home.is_dir():
        return set()
    return {entry.name.casefold() for entry in home.iterdir()}


def pairing_dirs(home: Path) -> list[Path]:
    """The pairing directories under one model's ``pairings/<owner>/<repo>``.

    Symlinks and dot entries (temp directories) are skipped, never
    followed. Sorted by name.
    """
    if not home.is_dir() or home.is_symlink():
        return []
    return sorted(
        entry
        for entry in home.iterdir()
        if not entry.name.startswith(".") and entry.is_dir() and not entry.is_symlink()
    )


def iter_pairing_dirs(root: Path) -> list[tuple[str, Path]]:
    """``(model_id, directory)`` for every pairing in the archive, sorted.

    Raises:
        SourceArchiveError: ``pairings/`` is a symlink (exit 1); it
            could point anywhere on the host.
    """
    top = pairings_root(root)
    if top.is_symlink():
        raise SourceArchiveError(f"{top} is a symlink; refusing to walk it")
    if not top.is_dir():
        return []
    found: list[tuple[str, Path]] = []
    for owner in _real_subdirs(top):
        for repo in _real_subdirs(owner):
            model_id = f"{owner.name}/{repo.name}"
            found += [(model_id, directory) for directory in pairing_dirs(repo)]
    return found


def _real_subdirs(parent: Path) -> list[Path]:
    return sorted(
        entry
        for entry in parent.iterdir()
        if not entry.name.startswith(".") and entry.is_dir() and not entry.is_symlink()
    )
