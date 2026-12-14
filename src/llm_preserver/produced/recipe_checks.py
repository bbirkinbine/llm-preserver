"""``admit --config``, ``--aux`` and ``--reproducible`` checks (spec 0036 criteria 6-8).

A config is a file the command read (a merge config, a quantization
recipe): UTF-8 text of at most 1 MiB, stored under the version's
``recipe/configs/`` by base name, so two with the same base name are
refused. An auxiliary input (an imatrix, a calibration set) is hashed
and recorded by base name, SHA-256 and size; ``--aux`` never copies it
(ADR 0006 rule 3), ``--store-aux`` also copies it under ``recipe/auxiliary/``
(spec 0038), so two with the same base name across both flags are
refused too; it is only
stat'ed while the other checks run and hashed once they all pass,
since it may be large. ``--reproducible`` is recorded, never checked
against anything (ADR 0006 rule 7). Problems are collected, each
naming its flag, as :mod:`.checks` collects them.
"""

import hashlib
import stat
from dataclasses import dataclass
from pathlib import Path
from typing import cast, get_args

from llm_preserver import hashing
from llm_preserver.pairings.problems import Findings
from llm_preserver.render import clean_text
from llm_preserver.reserved_names import is_windows_reserved

from .recipe import (
    MAX_CONFIG_BYTES,
    RecipeAux,
    RecipeConfig,
    Reproducible,
    stored_aux_rel,
)

REPRODUCIBLE_VALUES: tuple[str, ...] = get_args(Reproducible)


@dataclass(frozen=True)
class CheckedConfig:
    """A ``--config`` that passed every check.

    Attributes:
        label: How problems and secret hits name it (``--config PATH``).
        name: Its base name, its file name under ``recipe/configs/``.
        content: Its bytes, stored verbatim.
        text: Its bytes decoded, for the secret scan.
    """

    label: str
    name: str
    content: bytes
    text: str

    def recipe_config(self) -> RecipeConfig:
        """The recipe's entry: base name and SHA-256."""
        return RecipeConfig(name=self.name, sha256=hashlib.sha256(self.content).hexdigest())


@dataclass(frozen=True)
class PendingAux:
    """An ``--aux`` or ``--store-aux`` file that exists, hashed only once every check passes.

    Attributes:
        label: How a problem names it (``--aux PATH`` or ``--store-aux PATH``).
        local: The file.
        stored: True for ``--store-aux``: a copy goes under ``recipe/auxiliary/``.
    """

    label: str
    local: Path
    stored: bool = False


@dataclass(frozen=True)
class StoredSource:
    """A local file to copy into the version, with the SHA-256 its check took (spec 0038).

    The staged copy is hashed again; a different hash means the file
    changed during the admission, and nothing is published.

    Attributes:
        label: How a problem names it (``--store-aux PATH``).
        local: The file to copy.
        rel: Its path inside the version (``recipe/auxiliary/<name>``).
        sha256: The SHA-256 the check took.
        size: Its size in bytes when checked.
    """

    label: str
    local: Path
    rel: str
    sha256: str
    size: int


RESERVED_NAME_DETAIL = (
    "its base name is a reserved Windows device name (con, prn, aux, nul, com1-9, lpt1-9), "
    "which an SMB file server lists under a mangled name; rename the file"
)


def check_configs(paths: list[Path], findings: Findings) -> list[CheckedConfig]:
    """Read and check every ``--config``; problems are collected."""
    checked: list[CheckedConfig] = []
    names: set[str] = set()
    for path in paths:
        label = f"--config {path}"
        found = _read_config(path, label, findings)
        if found is None:
            continue
        if found.name.casefold() in names:
            findings.add(2, label, f"another --config is also named {found.name}")
            continue
        names.add(found.name.casefold())
        checked.append(found)
    return checked


def _read_config(path: Path, label: str, findings: Findings) -> CheckedConfig | None:
    name = path.name
    if not name or clean_text(name, single_line=True) != name:
        findings.add(2, label, "its base name is empty or holds control characters")
        return None
    if is_windows_reserved(name):
        findings.add(2, label, RESERVED_NAME_DETAIL)
        return None
    try:
        info = path.stat()
        if not stat.S_ISREG(info.st_mode):
            findings.add(2, label, f"{path} is not a regular file")
            return None
        if info.st_size > MAX_CONFIG_BYTES:
            findings.add(2, label, f"larger than {MAX_CONFIG_BYTES} bytes")
            return None
        content = path.read_bytes()
    except OSError as exc:
        findings.add(2, label, f"cannot read it: {exc.strerror or exc}")
        return None
    if len(content) > MAX_CONFIG_BYTES:
        findings.add(2, label, f"larger than {MAX_CONFIG_BYTES} bytes")
        return None
    try:
        text = content.decode("utf-8")
    except UnicodeDecodeError:
        findings.add(2, label, "not UTF-8 text")
        return None
    return CheckedConfig(label=label, name=name, content=content, text=text)


def check_aux(aux: list[Path], store_aux: list[Path], findings: Findings) -> list[PendingAux]:
    """Check every ``--aux`` and ``--store-aux`` is a readable regular file; hashing comes later.

    The recipe records each by base name, so two with the same base
    name across both flags (compared case-insensitively, as configs
    are) are refused. A ``--store-aux`` base name becomes a file name
    under ``recipe/auxiliary/``, so an empty, control-character, or
    reserved Windows device name is refused, as ``--config`` refuses one
    (spec 0038 criterion 13).
    """
    pending: list[PendingAux] = []
    names: set[str] = set()
    flagged = [("--aux", path) for path in aux] + [("--store-aux", path) for path in store_aux]
    for flag, path in flagged:
        label = f"{flag} {path}"
        stored = flag == "--store-aux"
        if stored and (not path.name or clean_text(path.name, single_line=True) != path.name):
            findings.add(2, label, "its base name is empty or holds control characters")
            continue
        if stored and is_windows_reserved(path.name):
            findings.add(2, label, RESERVED_NAME_DETAIL)
            continue
        if path.name.casefold() in names:
            findings.add(2, label, f"another --aux or --store-aux is also named {path.name}")
            continue
        names.add(path.name.casefold())
        try:
            info = path.stat()
        except OSError as exc:
            findings.add(2, label, f"cannot read it: {exc.strerror or exc}")
            continue
        if not stat.S_ISREG(info.st_mode):
            findings.add(2, label, f"{path} is not a regular file")
            continue
        pending.append(PendingAux(label=label, local=path, stored=stored))
    return pending


def hash_aux(
    pending: list[PendingAux], findings: Findings
) -> tuple[list[RecipeAux], list[StoredSource]]:
    """Hash each auxiliary input (through the late-bound ``hashing.sha256_of``).

    Returns:
        The recipe's ``aux`` entries, and the stored ones as sources to
        copy into ``recipe/auxiliary/``, each with the hash taken here.
    """
    hashed: list[RecipeAux] = []
    sources: list[StoredSource] = []
    for aux in pending:
        try:
            taken = steady_hash(aux.local, aux.label, findings)
        except OSError as exc:
            findings.add(2, aux.label, f"cannot read it: {exc.strerror or exc}")
            continue
        if taken is None:
            continue
        digest, size = taken
        name = aux.local.name
        hashed.append(RecipeAux(name=name, sha256=digest, size=size, stored=aux.stored))
        if aux.stored:
            sources.append(StoredSource(aux.label, aux.local, stored_aux_rel(name), digest, size))
    return hashed, sources


def steady_hash(path: Path, label: str, findings: Findings) -> tuple[str, int] | None:
    """``(sha256, size)`` of ``path``, the size the same before and after the hash.

    The hash goes through the late-bound ``hashing.sha256_of``. A file
    whose size changed while it was hashed is a code-5 "changed during
    admit" problem, so the recipe never records a size that disagrees
    with the hashed bytes.

    Returns:
        The hash and size, or None once the problem is added.

    Raises:
        OSError: The file could not be stat'ed or read.
    """
    before = path.stat().st_size
    digest = hashing.sha256_of(path)
    after = path.stat().st_size
    if after != before:
        detail = f"it was {before} bytes when hashing began and {after} bytes after"
        findings.add(5, label, changed_during_admit(detail))
        return None
    return digest, after


def changed_during_admit(detail: str) -> str:
    """The code-5 detail for a file that changed while ``admit`` read it."""
    return (
        f"changed during admit: {detail}; nothing was admitted (run admit again once it is final)"
    )


def check_reproducible(value: str, findings: Findings) -> Reproducible | None:
    """``--reproducible`` as recorded; anything else is an exit-2 problem."""
    if value in REPRODUCIBLE_VALUES:
        return cast(Reproducible, value)  # checked against the Literal's values
    shown = clean_text(value, single_line=True)
    findings.add(2, "--reproducible", f"{shown!r} is not one of {', '.join(REPRODUCIBLE_VALUES)}")
    return None
