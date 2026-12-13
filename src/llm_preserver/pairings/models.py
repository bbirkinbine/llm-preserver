"""``pairing.json``: the immutable record of one pairing (spec 0033 criterion 7).

A pairing says which engine commit (plus dependency commits) ran which
archived model files with which launch line. ``pairing.json`` is the
source of truth; ``PAIRING.md`` beside it is generated from it. Every
link is a :class:`~llm_preserver.references.Reference`: the engine and
its dependencies as ``commit`` references, each model file as a
``model-file`` reference pinned by the SHA-256 its record holds. A file
of a produced version (spec 0037 criterion 4) also carries a
``version``: a ``produced`` reference naming that version and pinned by
its recipe's SHA-256. A hub file has no ``version`` key at all.

Schema 2 (spec 0037 criterion 5) exists for produced files: a pairing
holding one is written with ``schema_version`` 2 and
``min_reader_version`` 2; a pairing of hub files only is still written
as schema 1, byte for byte as before, so older tools keep reading it.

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

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SerializerFunctionWrapHandler,
    ValidationError,
    model_serializer,
    model_validator,
)

from llm_preserver.file_versions import reader_verdict
from llm_preserver.records import MAX_METADATA_BYTES
from llm_preserver.references import Reference, parse_file_target

PAIRING_SCHEMA_VERSION = 2
"""The newest ``pairing.json`` format this tool reads and writes."""

HUB_ONLY_SCHEMA_VERSION = 1
"""The format a pairing of hub files only is written in (spec 0037 criterion 5)."""

PRODUCED_SCHEMA_VERSION = 2
"""The format, and ``min_reader_version``, of a pairing holding a produced file."""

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
        version: For a file of a produced version, the ``produced``
            reference naming exactly that version (``@NS/NAME/v<N>``),
            pinned by its recipe SHA-256; None for a hub file, and then
            left out of the dump.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    role: Role
    ref: Reference
    version: Reference | None = None

    @model_validator(mode="after")
    def _model_file_kind(self) -> "PairedFile":
        if self.ref.kind != "model-file":
            raise ValueError(f"a paired file needs a model-file reference, not {self.ref.kind}")
        home, _ = parse_file_target(self.ref.target)
        if not home.startswith("@"):
            if self.version is not None:
                raise ValueError("a hub model's file carries no version pin")
            return self
        if self.version is None or self.version.kind != "produced":
            raise ValueError(f"a file of {home} needs a produced reference to its version")
        if self.version.target != home:
            raise ValueError(f"a file of {home} cannot be pinned by {self.version.target}")
        return self

    @model_serializer(mode="wrap")
    def _without_empty_version(self, handler: SerializerFunctionWrapHandler) -> dict[str, object]:
        """The dump; a hub file's has no ``version`` key, so schema 1 stays byte-identical."""
        dumped: dict[str, object] = handler(self)
        if self.version is None:
            dumped.pop("version", None)
        return dumped

    @property
    def produced(self) -> bool:
        """True for a file of a produced version."""
        return self.version is not None


class PairingFile(BaseModel):
    """The whole ``pairing.json``.

    Attributes:
        schema_version: This file's format version (1 when this tool
            wrote it for hub files only, 2 when it holds a produced
            file; higher for a newer-readable file).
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
        if self.schema_version < PRODUCED_SCHEMA_VERSION and any(
            paired.produced for paired in self.files
        ):
            raise ValueError("a schema-1 pairing cannot hold a file of a produced version")
        return self

    def primary(self) -> PairedFile:
        """The one file whose role is ``primary``."""
        return next(paired for paired in self.files if paired.role == "primary")

    def content_key(self) -> tuple[object, ...]:
        """What makes two pairings the same route (criterion 6a).

        Files and roles, each produced file's version pin (spec 0037
        criterion 4), the commits, the launch line and the note; never
        the id or the date. Order of ``--file`` and ``--depends`` does
        not matter.
        """
        return (
            (self.engine.target, self.engine.pin),
            tuple(sorted((ref.target, ref.pin) for ref in self.depends)),
            tuple(sorted(_file_key(paired) for paired in self.files)),
            self.launch,
            self.note,
        )

    def to_json_text(self) -> str:
        """The canonical file text: sorted keys, indent 2, one trailing newline.

        Schema 2 and later also carry ``min_reader_version`` 2: a tool
        that reads only schema 1 must report the file as newer.
        """
        dumped = self.model_dump(mode="json")
        if self.schema_version >= PRODUCED_SCHEMA_VERSION:
            dumped["min_reader_version"] = PRODUCED_SCHEMA_VERSION
        return json.dumps(dumped, indent=2, sort_keys=True) + "\n"


def written_schema_version(files: list[PairedFile]) -> int:
    """The ``schema_version`` a new pairing of ``files`` is written with.

    2 when any file belongs to a produced version, else 1: raise the
    format only when the content needs it (spec 0037 criterion 5).
    """
    if any(paired.produced for paired in files):
        return PRODUCED_SCHEMA_VERSION
    return HUB_ONLY_SCHEMA_VERSION


def _file_key(paired: PairedFile) -> tuple[str, str, str, str, str]:
    """One file's part of :meth:`PairingFile.content_key`; empty version fields for a hub file."""
    version = paired.version
    return (
        paired.role,
        paired.ref.target,
        paired.ref.pin,
        version.target if version is not None else "",
        version.pin if version is not None else "",
    )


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
