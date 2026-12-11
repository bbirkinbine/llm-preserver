"""The ``sources/sources.json`` file format (spec 0031 criteria 7, 9a).

``{"schema_version": 1, "sources": [...]}``. Each entry records the URL
as first supplied, the bare repo's path relative to the archive root
(so a moved mount still resolves), when it was added and last
successfully synced (ISO-8601 UTC), and its pins.

The pin shape is fixed now, though only spec 0031 pass 2 writes pins,
so the file format does not change between the passes: a pin holds its
direct submodule links as ``commit`` :class:`Reference`\\ s plus the
links it could not follow. Each submodule repo has its own entry and
its own pin, so the full closure is derived, never stored twice.
"""

from datetime import UTC, datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

from llm_preserver.references import Reference, normalize_full_sha

SOURCES_SCHEMA_VERSION = 1
"""The ``sources.json`` format this tool reads and writes."""


def utc_now() -> datetime:
    """The current time in UTC, to the second."""
    return datetime.now(UTC).replace(microsecond=0)


class UnresolvedLink(BaseModel):
    """A submodule a pin names but the tool could not fetch or pin.

    Attributes:
        path: The gitlink's path in the parent tree.
        url: The submodule URL as ``.gitmodules`` gives it (redacted),
            or empty when the gitlink has no ``.gitmodules`` entry.
        sha: The gitlink's commit, lowercase 40-hex.
        reason: Why it was not followed.
    """

    model_config = ConfigDict(extra="forbid")

    path: str
    url: str
    sha: str
    reason: str


class SourcePin(BaseModel):
    """One commit held by ``refs/llm-preserver/pinned/<sha>``.

    Attributes:
        sha: The pinned commit, lowercase 40-hex.
        pinned_at: When the pin was made.
        submodules: The commit's direct submodule links.
        unresolved: Submodule links that could not be followed.
    """

    model_config = ConfigDict(extra="forbid")

    sha: str
    pinned_at: datetime
    submodules: list[Reference] = Field(default_factory=list)
    unresolved: list[UnresolvedLink] = Field(default_factory=list)

    @field_validator("sha", mode="before")
    @classmethod
    def _full_lowercase_sha(cls, value: object) -> str:
        return normalize_full_sha(value)


class SourceEntry(BaseModel):
    """One declared source repo.

    Attributes:
        url: The URL as first supplied (trailing ``/`` trimmed).
        path: ``sources/<host>/<owner>/<repo>.git``, relative to the
            archive root.
        added_at: When ``sources add`` first declared it.
        last_synced_at: The last successful fetch (``add`` counts).
        pins: The commits pinned in this repo.
    """

    model_config = ConfigDict(extra="forbid")

    url: str
    path: str
    added_at: datetime
    last_synced_at: datetime | None = None
    pins: list[SourcePin] = Field(default_factory=list)


class SourcesFile(BaseModel):
    """The whole ``sources.json``.

    Attributes:
        schema_version: This file's format version.
        sources: Every declared repo, in the order declared.
    """

    model_config = ConfigDict(extra="forbid")

    schema_version: int = SOURCES_SCHEMA_VERSION
    sources: list[SourceEntry] = Field(default_factory=list)
