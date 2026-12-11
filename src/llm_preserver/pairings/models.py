"""``pairing.json``: the immutable record of one pairing (spec 0033 criterion 7).

A pairing says which engine commit (plus dependency commits) ran which
archived model files with which launch line. ``pairing.json`` is the
source of truth; ``PAIRING.md`` beside it is generated from it. Every
link is a :class:`~llm_preserver.references.Reference`: the engine and
its dependencies as ``commit`` references, each model file as a
``model-file`` reference pinned by the SHA-256 its record holds.

A ``pairing.json`` whose ``schema_version`` is newer than this tool is
reported as newer, never as corrupt (the issue #69 precedent
``load_sources`` follows).
"""

import json
from datetime import datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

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
    """A ``pairing.json`` whose ``schema_version`` is newer than this tool."""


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
        return self


class StoredFile(BaseModel):
    """A file stored inside the pairing directory (``patch.diff``, ``files/*``).

    Attributes:
        name: Its path relative to the pairing directory.
        sha256: The lowercase 64-hex SHA-256 of its bytes.
        size: Its size in bytes.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    size: int = Field(ge=0)


class PairingFile(BaseModel):
    """The whole ``pairing.json``.

    Attributes:
        schema_version: This file's format version (1).
        id: The pairing directory's name, ``<YYYY-MM-DD>-<engine>[-N]``.
        model_id: The primary file's model id; the pairing is filed
            under ``pairings/<model_id>/``.
        created_at: When the pairing was recorded (UTC).
        engine: The engine commit, a ``commit`` reference.
        depends: Dependency commits, each a ``commit`` reference.
        files: The model files and their roles; exactly one primary.
        launch: The launch line, verbatim; None when not given.
        note: Free text, verbatim; None when not given.
        dirty: True when the route ran from a modified checkout.
        patch: ``patch.diff`` against the engine commit, if any.
        copies: Files copied into ``files/``.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: int
    id: str
    model_id: str
    created_at: datetime
    engine: Reference
    depends: list[Reference] = Field(default_factory=list)
    files: list[PairedFile]
    launch: str | None = None
    note: str | None = None
    dirty: bool = False
    patch: StoredFile | None = None
    copies: list[StoredFile] = Field(default_factory=list)

    @model_validator(mode="after")
    def _consistent(self) -> "PairingFile":
        if self.schema_version != PAIRING_SCHEMA_VERSION:
            raise ValueError(f"schema_version must be {PAIRING_SCHEMA_VERSION}")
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

        Files and roles, the commits, the launch line, the note, the
        dirty flag, and the patch and copy hashes; never the id or the
        date. Order of ``--file`` and ``--depends`` does not matter.
        """
        return (
            (self.engine.target, self.engine.pin),
            tuple(sorted((ref.target, ref.pin) for ref in self.depends)),
            tuple(sorted((f.role, f.ref.target, f.ref.pin) for f in self.files)),
            self.launch,
            self.note,
            self.dirty,
            self.patch.sha256 if self.patch is not None else None,
            tuple(sorted((copy.name, copy.sha256) for copy in self.copies)),
        )

    def to_json_text(self) -> str:
        """The canonical file text: sorted keys, indent 2, one trailing newline."""
        return json.dumps(self.model_dump(mode="json"), indent=2, sort_keys=True) + "\n"


def load_pairing(directory: Path) -> PairingFile:
    """Read and validate ``<directory>/pairing.json``.

    Raises:
        PairingNewerError: Its ``schema_version`` is newer than this
            tool's; the file may be valid for a newer tool.
        PairingReadError: It is missing, a symlink, implausibly large,
            not JSON, or not a valid schema-1 pairing.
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
    claimed = loaded.get("schema_version") if isinstance(loaded, dict) else None
    is_int = isinstance(claimed, int) and not isinstance(claimed, bool)
    if is_int and isinstance(claimed, int) and claimed > PAIRING_SCHEMA_VERSION:
        raise PairingNewerError(
            f"{path} has schema_version {claimed}, newer than this tool's "
            f"{PAIRING_SCHEMA_VERSION}; upgrade llm-preserver to read it"
        )
    try:
        return PairingFile.model_validate(loaded)
    except ValidationError as exc:
        errors = exc.errors(include_input=False, include_url=False)
        where = ".".join(str(part) for part in errors[0]["loc"]) if errors else "<root>"
        raise PairingReadError(
            f"{path} is not a valid pairing.json ({len(errors)} problem(s); first at {where})"
        ) from exc
