"""``admit --config``, ``--aux`` and ``--reproducible`` checks (spec 0036 criteria 6-8).

A config is a file the command read (a merge config, a quantization
recipe): UTF-8 text of at most 1 MiB, stored under the version's
``recipe/configs/`` by base name, so two with the same base name are
refused. An auxiliary input (an imatrix, a calibration set) is hashed
and recorded by base name, SHA-256 and size, never copied (ADR 0006
rule 3), so two with the same base name are refused too; it is only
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

from .recipe import MAX_CONFIG_BYTES, RecipeAux, RecipeConfig, Reproducible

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
    """An ``--aux`` file that exists, hashed only once every check passes.

    Attributes:
        label: How a problem names it (``--aux PATH``).
        local: The file.
    """

    label: str
    local: Path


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


def check_aux(paths: list[Path], findings: Findings) -> list[PendingAux]:
    """Check every ``--aux`` is a readable regular file; hashing comes later.

    The recipe records each by base name, so two with the same base
    name (compared case-insensitively, as configs are) are refused.
    """
    pending: list[PendingAux] = []
    names: set[str] = set()
    for path in paths:
        label = f"--aux {path}"
        if path.name.casefold() in names:
            findings.add(2, label, f"another --aux is also named {path.name}")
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
        pending.append(PendingAux(label=label, local=path))
    return pending


def hash_aux(pending: list[PendingAux], findings: Findings) -> list[RecipeAux]:
    """Hash each auxiliary input (through the late-bound ``hashing.sha256_of``)."""
    hashed: list[RecipeAux] = []
    for aux in pending:
        try:
            size = aux.local.stat().st_size
            digest = hashing.sha256_of(aux.local)
        except OSError as exc:
            findings.add(2, aux.label, f"cannot read it: {exc.strerror or exc}")
            continue
        hashed.append(RecipeAux(name=aux.local.name, sha256=digest, size=size))
    return hashed


def check_reproducible(value: str, findings: Findings) -> Reproducible | None:
    """``--reproducible`` as recorded; anything else is an exit-2 problem."""
    if value in REPRODUCIBLE_VALUES:
        return cast(Reproducible, value)  # checked against the Literal's values
    shown = clean_text(value, single_line=True)
    findings.add(2, "--reproducible", f"{shown!r} is not one of {', '.join(REPRODUCIBLE_VALUES)}")
    return None
