"""``FileEntry``: one file of an archived artifact, and its validation.

Split out of ``records.schema`` (spec 0030 pass 0) to keep that module
under the 300-line cap. ``records.schema`` and ``records`` both
re-export ``FileEntry``, so every existing import keeps working.
"""

import datetime
from pathlib import PurePosixPath
from typing import Literal

from pydantic import Field, field_validator, model_validator

from llm_preserver.records.common import (
    _COMMIT_HASH_PATTERN,
    _SHA256_PATTERN,
    TOOL_OWNED_ROOT_FILENAMES,
    FileSource,
    Provenance,
    _PreservingModel,
)

Transport = Literal["client-default", "http", "http-fallback"]
"""How a file's bytes were requested from the hub (schema v6, spec 0030).

``http`` — the tool forced plain HTTP (a ``--max-rate`` cap,
``HF_HUB_DISABLE_XET`` set, or no ``hf-xet`` installed). ``http-fallback``
— the first fetch failed the SHA-256 gate and a plain-HTTP retry produced
the archived bytes. ``client-default`` — the client chose the transport
(Xet or plain HTTP) inside the download call, which nothing public
reveals. There is deliberately no ``xet``: the tool cannot know it.
"""


class ClientVersions(_PreservingModel):
    """The Hugging Face client stack a file was fetched with (schema v6).

    Attributes:
        huggingface_hub: Installed ``huggingface-hub`` distribution version.
        hf_xet: Installed ``hf-xet`` distribution version; None when the
            distribution was not installed.
    """

    huggingface_hub: str
    hf_xet: str | None


class FileEntry(_PreservingModel):
    """One file belonging to an archived artifact.

    Attributes:
        path: Path relative to the model directory, upstream filename
            preserved verbatim (ADR 0001).
        sha256: Hex digest of the file, or None when not yet hashed.
        size: Size in bytes, or None when unknown.
        source: Whether the file is *original* (sacred, never
            regenerable: weights, tokenizer, license) or *generated*
            (regenerable from originals plus the record).
        provenance: How this file's hash was established (schema v2):
            ``verified`` when the local SHA256 matched a hub-declared
            hash, ``hashed-locally`` when the hub published no hash to
            check against, ``unverified`` for imports with no source
            check. None means unknown (e.g. a v1 record).
        revision: Full commit hash *this file* was downloaded (or
            adopted) at. Distinct from the artifact-level ``revision``,
            which tracks the most recent pull: per-file pins mean a
            merged artifact never implies older files were resolved at
            a newer commit. None when unknown (e.g. a v1 record).
        superseded_from: For a copy a replacement moved aside (spec
            0027), the path it occupied before the move; None for a
            live file. Checked by the same validator as ``path``.
        superseded_on: UTC date of that replacement; set exactly when
            ``superseded_from`` is.
        transport: How the archived bytes were requested (schema v6,
            spec 0030). None when unknown: a file adopted, reused from
            staging, copied from the local client cache, or archived by
            a pre-v6 tool. Never back-filled.
        client_versions: The client stack the bytes were fetched with;
            None exactly when unknown, as for ``transport``.
    """

    path: str
    sha256: str | None = Field(default=None, pattern=_SHA256_PATTERN)
    size: int | None = Field(default=None, ge=0)
    source: FileSource
    provenance: Provenance | None = None
    revision: str | None = Field(default=None, pattern=_COMMIT_HASH_PATTERN)
    superseded_from: str | None = None
    superseded_on: datetime.date | None = None
    transport: Transport | None = None
    client_versions: ClientVersions | None = None

    @property
    def is_superseded(self) -> bool:
        """Whether this entry is a copy a replacement moved aside."""
        return self.superseded_from is not None

    @model_validator(mode="after")
    def _superseded_fields_agree(self) -> "FileEntry":
        """Require both superseded fields or neither, never a self-reference."""
        if (self.superseded_from is None) != (self.superseded_on is None):
            raise ValueError("superseded_from and superseded_on must be set together")
        if self.superseded_from is not None and self.superseded_from == self.path:
            raise ValueError("a superseded copy cannot have been superseded from its own path")
        return self

    @field_validator("superseded_from")
    @classmethod
    def _superseded_from_stays_in_model_dir(cls, value: str | None) -> str | None:
        """Apply the ``path`` rules to the path a superseded copy left."""
        return None if value is None else cls._path_stays_in_model_dir(value)

    @field_validator("path")
    @classmethod
    def _path_stays_in_model_dir(cls, value: str) -> str:
        """Reject paths that could escape the model directory.

        Filenames are upstream-supplied (hub repos name their own
        files), so a record must never carry an absolute path, a
        ``..`` segment, backslashes, or control characters — C0, DEL,
        and the C1 range alike (a newline could forge rows in the
        rendered provenance table; C1 covers OSC/DCS introducers).
        """
        if (
            not value
            or "\\" in value
            or any(ord(ch) < 0x20 or 0x7F <= ord(ch) <= 0x9F for ch in value)
        ):
            raise ValueError("file path must be a non-empty POSIX relative path")
        as_posix = PurePosixPath(value)
        if as_posix.is_absolute() or ".." in as_posix.parts:
            raise ValueError("file path must stay relative to the model directory (no '..')")
        if value in TOOL_OWNED_ROOT_FILENAMES:
            raise ValueError(f"{value!r} is a tool-owned file, not an archivable payload path")
        return value
