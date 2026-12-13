"""A record's file entries and their on-disk check (spec 0033; spec 0037 D1).

A leaf module: it imports no other ``pairings`` module but
:mod:`.problems`, so :mod:`llm_preserver.produced.chain_inputs` can use
these helpers while :mod:`.produced_files` imports that resolver,
without an import cycle. Both functions are re-exported from their
former homes (:mod:`.inputs` and :mod:`.checks`).
"""

import stat
from pathlib import Path

from llm_preserver.records import FileEntry, ModelRecord

from .problems import Findings


def find_file_entry(record: ModelRecord, path: str) -> FileEntry | None:
    """The record's entry for ``path``, or None."""
    for artifact in record.artifacts:
        for entry in artifact.files:
            if entry.path == path:
                return entry
    return None


def check_entry_on_disk(text: str, entry: FileEntry, path: Path, findings: Findings) -> None:
    """Check the archived file at ``path`` against its record ``entry``.

    A file that is missing, cannot be stat'ed, is not a regular file, or
    has a size other than the recorded one is code 5. The bytes are not
    re-hashed; ``verify`` does that. Shared by ``pair add`` and
    ``admit`` (spec 0036 criterion 3).

    Args:
        text: The argument that named the file (for the problem report).
        entry: The record's entry for it.
        path: Where it is archived.
        findings: Where problems are collected.
    """
    try:
        info = path.lstat()
    except FileNotFoundError:
        findings.add(5, text, f"the record lists it but {path} is missing")
        return
    except OSError as exc:
        findings.add(5, text, f"cannot stat {path}: {exc.strerror or exc}")
        return
    if not stat.S_ISREG(info.st_mode):
        findings.add(5, text, f"{path} is not a regular file")
    elif entry.size is not None and info.st_size != entry.size:
        findings.add(5, text, f"{path} is {info.st_size} bytes but its record says {entry.size}")
