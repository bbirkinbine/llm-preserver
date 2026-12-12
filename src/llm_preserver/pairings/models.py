"""``pairing.json``: the immutable record of one pairing (spec 0033 criterion 7).

A pairing says which engine commit (plus dependency commits) ran which
archived model files with which launch line. ``pairing.json`` is the
source of truth; ``PAIRING.md`` beside it is generated from it. Every
link is a :class:`~llm_preserver.references.Reference`: the engine and
its dependencies as ``commit`` references, each model file as a
``model-file`` reference pinned by the SHA-256 its record holds.

A ``pairing.json`` may carry ``min_reader_version`` (spec 0034
criterion 7; absent, it equals ``schema_version``). A newer file whose
``min_reader_version`` this tool meets is read, ignoring the fields this
tool does not know at every nesting level; any other newer file, or a
readable one that still fails validation, is reported as newer, never as
corrupt (the issue #69 precedent ``load_sources`` follows). No tool
rewrites a ``pairing.json``, so reading a newer one is always safe.
"""

import json
from datetime import datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from llm_preserver.file_versions import reader_verdict
from llm_preserver.records import MAX_METADATA_BYTES
from llm_preserver.references import Reference

PAIRING_SCHEMA_VERSION = 1
"""The ``pairing.json`` format this tool reads and writes."""

PAIRING_FILENAME = "pairing.json"
PAIRING_MD_FILENAME = "PAIRING.md"

Role = Literal["primary", "projector", "draft", "adapter", "encoder", "vae", "other"]
"""What a model file does in the route (criterion 2)."""

ROLES: tuple[str, ...] = ("primary", "projector", "draft", "adapter", "encoder", "vae", "other")


class PairingReadError(Exception):
    """A ``pairing.json`` that cannot be read or is not a valid pairing."""


class PairingNewerError(PairingReadError):
    """A ``pairing.json`` that needs a newer reader than this tool."""


class PairedFile(BaseModel):
    """One model file in a pairing.

    Attributes:
        role: What the file does in the route.
        ref: The ``model-file`` reference naming and pinning it.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    role: Role
    ref: Reference

    @model_validator(mode="after")
    def _model_file_kind(self) -> "PairedFile":
        if self.ref.kind != "model-file":
            raise ValueError(f"a paired file needs a model-file reference, not {self.ref.kind}")
        if self.ref.target.startswith("@"):
            # Pairings on produced versions are spec 0037's (spec 0036 non-goal).
            raise ValueError("a paired file must be a hub model's file; produced versions are not")
        return self


class PairingFile(BaseModel):
    """The whole ``pairing.json``.

    Attributes:
        schema_version: This file's format version (1 when this tool
            wrote it; higher for a newer-readable file).
        id: The pairing directory's name, ``<YYYY-MM-DD>-<engine>[-N]``.
        model_id: The primary file's model id; the pairing is filed
            under ``pairings/<model_id>/``.
        created_at: When the pairing was recorded (UTC).
        engine: The engine commit, a ``commit`` reference.
        depends: Dependency commits, each a ``commit`` reference.
        files: The model files and their roles; exactly one primary.
        launch: The launch line, verbatim; None when not given.
        note: Free text, verbatim; None when not given.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    # Strict: lax mode would read "2" as 2 (spec 0034 review).
    schema_version: int = Field(strict=True)
    id: str
    model_id: str
    created_at: datetime
    engine: Reference
    depends: list[Reference] = Field(default_factory=list)
    files: list[PairedFile]
    launch: str | None = None
    note: str | None = None

    @model_validator(mode="after")
    def _consistent(self) -> "PairingFile":
        # The loader gates newer files (spec 0034 criterion 7).
        if self.schema_version < 1:
            raise ValueError("schema_version must be at least 1")
        for reference in [self.engine, *self.depends]:
            if reference.kind != "commit":
                raise ValueError(f"engine and depends need commit references, not {reference.kind}")
        primaries = sum(1 for paired in self.files if paired.role == "primary")
        if primaries != 1:
            raise ValueError(f"a pairing needs exactly one primary file, found {primaries}")
        return self

    def primary(self) -> PairedFile:
        """The one file whose role is ``primary``."""
        return next(paired for paired in self.files if paired.role == "primary")

    def content_key(self) -> tuple[object, ...]:
        """What makes two pairings the same route (criterion 6a).

        Files and roles, the commits, the launch line and the note;
        never the id or the date. Order of ``--file`` and ``--depends``
        does not matter.
        """
        return (
            (self.engine.target, self.engine.pin),
            tuple(sorted((ref.target, ref.pin) for ref in self.depends)),
            tuple(sorted((f.role, f.ref.target, f.ref.pin) for f in self.files)),
            self.launch,
            self.note,
        )

    def to_json_text(self) -> str:
        """The canonical file text: sorted keys, indent 2, one trailing newline."""
        return json.dumps(self.model_dump(mode="json"), indent=2, sort_keys=True) + "\n"


def load_pairing(directory: Path) -> PairingFile:
    """Read and validate ``<directory>/pairing.json``.

    ``min_reader_version`` is not a model field: it is checked, then
    dropped before validation.

    Raises:
        PairingNewerError: It needs a newer reader than this tool (spec
            0034 criterion 7); the file may be valid for a newer tool.
        PairingReadError: It is missing, a symlink, implausibly large,
            not JSON, or not a valid pairing.
    """
    path = directory / PAIRING_FILENAME
    try:
        if path.is_symlink():
            raise PairingReadError(f"{path} is a symlink; refusing to read it")
        if path.stat().st_size > MAX_METADATA_BYTES:
            raise PairingReadError(f"{path} is implausibly large; refusing to read it")
        loaded: object = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise PairingReadError(f"cannot read {path}: {exc}") from exc
    verdict = reader_verdict(loaded, PAIRING_SCHEMA_VERSION)
    if verdict == "newer":
        raise _newer_error(path, loaded)
    if isinstance(loaded, dict):
        loaded = {key: value for key, value in loaded.items() if key != "min_reader_version"}
    try:
        if verdict == "readable":
            return PairingFile.model_validate(loaded, extra="ignore")
        return PairingFile.model_validate(loaded)
    except ValidationError as exc:
        if verdict == "readable":
            raise _newer_error(path, loaded) from exc
        errors = exc.errors(include_input=False, include_url=False)
        where = ".".join(str(part) for part in errors[0]["loc"]) if errors else "<root>"
        raise PairingReadError(
            f"{path} is not a valid pairing.json ({len(errors)} problem(s); first at {where})"
        ) from exc


def _newer_error(path: Path, loaded: object) -> PairingNewerError:
    """The "newer than this tool, upgrade" report for ``path``."""
    claimed = loaded.get("schema_version") if isinstance(loaded, dict) else None
    return PairingNewerError(
        f"{path} has schema_version {claimed}, newer than this tool's "
        f"{PAIRING_SCHEMA_VERSION}; upgrade llm-preserver to read it"
    )
