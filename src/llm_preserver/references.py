"""The typed, pinned cross-link of ADR 0004 rule 12.

A :class:`Reference` names another archived thing by an immutable pin
and records its own format version (``ref_version``) and the target's
schema version when the link was made, so either side can change format
without the other misreading it. Two kinds exist:

* ``commit`` (spec 0031): the target is a source repo's URL and the pin
  is a full 40-hex commit SHA, stored lowercase.
* ``model-file`` (spec 0033): the target is ``<owner>/<repo>/<path>``
  (an archived model id, then a path inside its directory; id parts
  hold no ``/``, so it splits unambiguously), the pin is the lowercase
  64-hex SHA-256 the model's record holds, and
  ``target_schema_version`` is the record's ``record_schema_version``.

The ``pairing`` and ``produced`` kinds arrive with the specs that first
use them; until then they are refused.
"""

import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, ValidationInfo, field_validator

from llm_preserver.records import ID_COMPONENT_RE

REFERENCE_VERSION = 1
"""The current ``ref_version``; bumped when the link format changes."""

FULL_SHA_RE = re.compile(r"[0-9a-f]{40}")
SHA256_RE = re.compile(r"[0-9a-f]{64}")

ReferenceKind = Literal["commit", "model-file"]


def normalize_full_sha(value: object) -> str:
    """Lowercase a full 40-hex SHA, or raise ``ValueError``.

    Raises:
        ValueError: Not a string of exactly 40 hex digits (an
            abbreviated SHA, a branch or tag name, anything else).
    """
    if not isinstance(value, str):
        raise ValueError("a commit pin must be a string")
    lowered = value.lower()
    if not FULL_SHA_RE.fullmatch(lowered):
        raise ValueError("a commit pin must be a full 40-hex SHA")
    return lowered


def normalize_sha256(value: object) -> str:
    """Lowercase a 64-hex SHA-256 digest, or raise ``ValueError``.

    Raises:
        ValueError: Not a string of exactly 64 hex digits.
    """
    if not isinstance(value, str):
        raise ValueError("a model-file pin must be a string")
    lowered = value.lower()
    if not SHA256_RE.fullmatch(lowered):
        raise ValueError("a model-file pin must be a 64-hex SHA-256")
    return lowered


def split_model_file_target(target: str) -> tuple[str, str]:
    """Split a ``model-file`` target into ``(model_id, path)``.

    Raises:
        ValueError: Not ``<owner>/<repo>/<path>`` with valid id parts
            and a relative path holding no empty segment.
    """
    owner, _, rest = target.partition("/")
    repo, _, path = rest.partition("/")
    if not ID_COMPONENT_RE.fullmatch(owner) or not ID_COMPONENT_RE.fullmatch(repo):
        raise ValueError(f"a model-file target must start with <owner>/<repo>/, got {target!r}")
    if not path or any(segment in {"", ".", ".."} for segment in path.split("/")):
        raise ValueError(f"a model-file target needs a relative file path, got {target!r}")
    return f"{owner}/{repo}", path


class Reference(BaseModel):
    """One pinned link to another archived object.

    Attributes:
        ref_version: This link's own format version.
        kind: What the target is: ``commit`` or ``model-file``.
        target: The target's id; for ``commit``, the source repo URL;
            for ``model-file``, ``<owner>/<repo>/<path>``.
        pin: The immutable pin; for ``commit``, the lowercase 40-hex
            SHA; for ``model-file``, the lowercase 64-hex SHA-256.
        target_schema_version: The target's schema version when the
            link was made; for ``commit``, the ``sources.json``
            ``schema_version``; for ``model-file``, the record's
            ``record_schema_version``.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    ref_version: int = REFERENCE_VERSION
    kind: ReferenceKind
    target: str
    pin: str
    target_schema_version: int

    @field_validator("target")
    @classmethod
    def _target_shape(cls, value: str, info: ValidationInfo) -> str:
        if info.data.get("kind") == "model-file":
            split_model_file_target(value)
        return value

    @field_validator("pin", mode="before")
    @classmethod
    def _lowercase_pin(cls, value: object, info: ValidationInfo) -> str:
        if info.data.get("kind") == "model-file":
            return normalize_sha256(value)
        return normalize_full_sha(value)
