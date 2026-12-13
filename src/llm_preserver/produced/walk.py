"""Walking produced versions for the archive's readers (spec 0036 criterion 18).

:func:`llm_preserver.archive.iter_model_dirs` skips the ``@`` creator
directories, so every hub-model reader is unchanged; the readers that
list produced versions (``status``, ``show``, ``verify``) walk them
here. Only real directories named like an id and a version count, as
:func:`~llm_preserver.produced.ids.produced_ids` and
:func:`~llm_preserver.produced.ids.existing_versions` decide; anything
else under an ``@`` namespace is a stray (:func:`produced_strays`),
which ``verify`` reports as drift, except an OS metadata file
(:func:`is_os_metadata`), which it names as a note
(:func:`produced_metadata`).
"""

import dataclasses
from pathlib import Path

from llm_preserver.archive import PRODUCED_PREFIX, ModelSummary, summarize_model_dir
from llm_preserver.layout import MODELS_DIRNAME
from llm_preserver.records import ID_COMPONENT_RE

from .ids import (
    VERSION_DIR_RE,
    ProducedId,
    existing_versions,
    produced_dir,
    produced_ids,
    version_dir,
)

OS_METADATA_NAMES = frozenset({".DS_Store", "Thumbs.db"})
"""Files Finder and Explorer write into any directory a person browses."""

APPLEDOUBLE_PREFIX = "._"
"""macOS AppleDouble files (``._<name>``), written beside files on non-HFS volumes."""


def is_os_metadata(path: Path) -> bool:
    """True for a regular file an OS file browser drops: ``.DS_Store``, ``Thumbs.db``, ``._*``.

    Such a file is not part of anything the tool wrote, and a person
    browsing the archive cannot help leaving it, so readers name it as
    a note, never as drift. A symlink or a directory by that name is
    not metadata.
    """
    named = path.name in OS_METADATA_NAMES or path.name.startswith(APPLEDOUBLE_PREFIX)
    return named and path.is_file() and not path.is_symlink()


def version_label(produced_id: ProducedId, version: int) -> str:
    """``@NAMESPACE/NAME v<N>``: how readers name one version."""
    return f"{produced_id} v{version}"


def iter_produced_versions(
    root: Path, produced_id: ProducedId | None = None
) -> list[tuple[ProducedId, int, Path]]:
    """``(id, N, version directory)`` for every version, by id then ``N``.

    Args:
        root: The archive root.
        produced_id: Only this id's versions (spelled exactly); None
            walks every produced id.

    Returns:
        One entry per version directory.
    """
    ids = produced_ids(root)
    if produced_id is not None:
        ids = [found for found in ids if found == produced_id]
    return [
        (found, number, version_dir(root, found, number))
        for found in ids
        for number in existing_versions(root, found)
    ]


def produced_summaries(root: Path) -> list[tuple[ProducedId, int, ModelSummary]]:
    """One ``status`` summary per produced version, labelled ``@NAMESPACE/NAME v<N>``.

    Read from the version's record alone, as hub summaries are: the size
    is the sum of its recorded output files. A version's record keeps
    ``license: null`` (its input licenses live in the recipe, decision
    D2), so a version is never flagged for a missing license. Each
    summary comes with its id and ``N``, so a reader never has to parse
    the label back (spec 0037: the version's pairing cell).

    Args:
        root: The archive root.

    Returns:
        ``(id, N, summary)`` per version, by id then version.
    """
    return [
        (
            produced_id,
            number,
            dataclasses.replace(
                summarize_model_dir(directory, version_label(produced_id, number)),
                missing_license=False,
            ),
        )
        for produced_id, number, directory in iter_produced_versions(root)
    ]


def produced_strays(root: Path, produced_id: ProducedId | None = None) -> list[str]:
    """Everything under ``models/@NAMESPACE/`` that is no valid id or ``v<N>`` directory.

    A Finder copy (``v2 copy``), a zero-padded hand copy (``v01``), a
    symlink, a loose file at the namespace or id level, an id directory
    whose name breaks the id rule, or an ``@`` entry that is not a real
    directory. An OS metadata file is not a stray
    (:func:`produced_metadata`). Only names are read; nothing is
    followed.

    Args:
        root: The archive root.
        produced_id: Only strays inside this id's directory; None
            covers every ``@`` namespace.

    Returns:
        Their paths relative to ``models/``, sorted.
    """
    entries = _loose_entries(root, produced_id)
    return sorted(path for path in entries if not _is_metadata(root, path))


def produced_metadata(root: Path, produced_id: ProducedId | None = None) -> list[str]:
    """OS metadata files loose under ``models/@NAMESPACE/`` or ``models/@NAMESPACE/NAME/``.

    Args:
        root: The archive root.
        produced_id: Only those inside this id's directory; None covers
            every ``@`` namespace.

    Returns:
        Their paths relative to ``models/``, sorted.
    """
    entries = _loose_entries(root, produced_id)
    return sorted(path for path in entries if _is_metadata(root, path))


def _is_metadata(root: Path, rel: str) -> bool:
    return is_os_metadata(root / MODELS_DIRNAME / rel)


def _loose_entries(root: Path, produced_id: ProducedId | None) -> list[str]:
    """Every entry under ``@`` namespaces that is no valid id or version directory."""
    models = root / MODELS_DIRNAME
    if produced_id is not None:
        return _version_strays(produced_dir(root, produced_id), models)
    if models.is_symlink() or not models.is_dir():
        return []
    strays: list[str] = []
    for namespace in models.iterdir():
        if not namespace.name.startswith(PRODUCED_PREFIX):
            continue
        valid = ID_COMPONENT_RE.fullmatch(namespace.name.removeprefix(PRODUCED_PREFIX))
        if not _real_dir(namespace) or valid is None:
            strays.append(namespace.relative_to(models).as_posix())
            continue
        for home in namespace.iterdir():
            if _real_dir(home) and ID_COMPONENT_RE.fullmatch(home.name):
                strays += _version_strays(home, models)
            else:
                strays.append(home.relative_to(models).as_posix())
    return strays


def _version_strays(home: Path, models: Path) -> list[str]:
    """Entries of an id directory that are not real ``v<N>`` directories."""
    if not _real_dir(home):
        return []
    return [
        child.relative_to(models).as_posix()
        for child in home.iterdir()
        if not (_real_dir(child) and VERSION_DIR_RE.fullmatch(child.name))
    ]


def _real_dir(path: Path) -> bool:
    return path.is_dir() and not path.is_symlink()
