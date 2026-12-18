"""Checks of the files inside one produced version (spec 0036 criterion 18).

A version never changes once admitted (ADR 0006 rule 10), so its
directory must hold exactly what its record and recipe name: the
outputs (checked by :func:`llm_preserver.verify.files._check_recorded_files`,
as hub payload is), ``recipe/recipe.json`` hashing to the SHA-256 the
record stores, each stored config hashing to the SHA-256 the recipe
pins, a ``manifest-sha256.txt`` that matches the record, the copies the
recipe stores (spec 0038; checked by
:mod:`llm_preserver.verify.produced_stored`), and nothing else but OS
metadata files (``.DS_Store``, ``Thumbs.db``, ``._*``), which are
noted, not drift. The recipe, the configs and the record are small, so
they are hashed under ``--quick`` too. Nothing here writes.
"""

import hashlib
import os
from pathlib import Path

from llm_preserver.produced.index import IndexedVersion
from llm_preserver.produced.recipe import (
    CONFIGS_DIRNAME,
    MAX_CONFIG_BYTES,
    MAX_RECIPE_BYTES,
    RECIPE_DIRNAME,
    recipe_path,
)
from llm_preserver.produced.stored_copies import stored_rels
from llm_preserver.produced.walk import is_os_metadata
from llm_preserver.records import (
    MANIFEST_FILENAME,
    MAX_METADATA_BYTES,
    RECORD_FILENAME,
    TOOL_OWNED_ROOT_FILENAMES,
)
from llm_preserver.verify.models import Problem

RECIPE_REL = f"{RECIPE_DIRNAME}/recipe.json"
CONFIGS_REL = f"{RECIPE_DIRNAME}/{CONFIGS_DIRNAME}"


def small_file_sha256(path: Path, limit: int = MAX_METADATA_BYTES) -> tuple[str | None, str | None]:
    """``(sha256, None)`` of a small metadata file, or ``(None, why not)``.

    A symlink, a non-file or a file larger than ``limit`` bytes is not
    read. The recipe and configs pass their own limits, which are at
    least what ``admit`` accepts (spec 0036 criterion 6).
    """
    try:
        if path.is_symlink():
            return None, "is a symlink"
        if not path.is_file():
            return None, "is missing"
        if path.stat().st_size > limit:
            return None, "is implausibly large"
        return hashlib.sha256(path.read_bytes()).hexdigest(), None
    except OSError as exc:
        return None, f"cannot be read: {exc.strerror or exc}"


def recipe_problems(entry: IndexedVersion) -> list[Problem]:
    """The recipe against the record's SHA-256, each config against the recipe's."""
    problems = []
    actual, why = small_file_sha256(recipe_path(entry.path), MAX_RECIPE_BYTES)
    if actual is None:
        problems.append(Problem.in_file(RECIPE_REL, why or ""))
    elif actual != entry.recipe_sha256:
        detail = f"hashes to {actual}, the record holds {entry.recipe_sha256}"
        problems.append(Problem.in_file(RECIPE_REL, detail))
    for config in entry.recipe.configs:
        rel = f"{CONFIGS_REL}/{config.name}"
        actual, why = small_file_sha256(entry.path / rel, MAX_CONFIG_BYTES)
        if actual is None:
            problems.append(Problem.in_file(rel, why or ""))
        elif actual != config.sha256.lower():
            detail = f"hashes to {actual}, the recipe pins {config.sha256}"
            problems.append(Problem.in_file(rel, detail))
    return problems


def unrecorded_problems(entry: IndexedVersion) -> list[Problem]:
    """Every file, symlink or link to a directory inside the version that nothing names.

    An OS metadata file is not one of them (:func:`os_metadata_notes`).
    """
    return [
        Problem.in_file(rel, "unrecorded (inside a version, which never changes)")
        for rel in _unexpected(entry)
        if not is_os_metadata(entry.path / rel)
    ]


def os_metadata_notes(entry: IndexedVersion) -> list[str]:
    """One note per OS metadata file (``.DS_Store``, ``Thumbs.db``, ``._*``) inside the version."""
    return [
        f"{rel}: an OS metadata file, not part of the version (not drift)"
        for rel in _unexpected(entry)
        if is_os_metadata(entry.path / rel)
    ]


def _unexpected(entry: IndexedVersion) -> list[str]:
    """Paths inside the version that its record and recipe do not name, sorted."""
    expected = set(TOOL_OWNED_ROOT_FILENAMES) | {RECIPE_REL}
    expected |= {item.path for artifact in entry.record.artifacts for item in artifact.files}
    expected |= {f"{CONFIGS_REL}/{config.name}" for config in entry.recipe.configs}
    expected |= stored_rels(entry.recipe)
    found = []
    for directory, dirnames, filenames in os.walk(entry.path, followlinks=False):
        base = Path(directory)
        links = [name for name in dirnames if (base / name).is_symlink()]
        for name in [*filenames, *links]:
            rel = (base / name).relative_to(entry.path).as_posix()
            if rel not in expected or (base / name).is_symlink():
                found.append(rel)
    return sorted(found)


def manifest_problems(entry: IndexedVersion) -> list[Problem]:
    """``manifest-sha256.txt`` against the record; verify never rewrites it."""
    record_sha256, why = small_file_sha256(entry.path / RECORD_FILENAME)
    if record_sha256 is None:
        return [Problem.in_file(RECORD_FILENAME, why or "")]
    expected = {
        item.path: item.sha256.lower()
        for artifact in entry.record.artifacts
        for item in artifact.files
        if item.sha256 is not None
    }
    expected[RECORD_FILENAME] = record_sha256
    path = entry.path / MANIFEST_FILENAME
    content, why = _small_text(path)
    if content is None:
        return [Problem.in_file(MANIFEST_FILENAME, why or "")]
    listed: dict[str, str] = {}
    for line in content.splitlines():
        digest, sep, rel = line.partition("  ")
        if not sep or rel in listed:
            return [Problem.in_file(MANIFEST_FILENAME, "not a manifest this tool wrote")]
        listed[rel] = digest.lower()
    if listed != expected:
        return [Problem.in_file(MANIFEST_FILENAME, "no longer matches the record")]
    return []


def _small_text(path: Path) -> tuple[str | None, str | None]:
    """A small metadata file's UTF-8 text, or ``(None, why not)``."""
    digest, why = small_file_sha256(path)
    if digest is None:
        return None, why
    try:
        return path.read_text(encoding="utf-8"), None
    except (OSError, UnicodeDecodeError) as exc:
        return None, f"cannot be read: {exc}"
