"""The typed, pinned cross-link of ADR 0004 rule 12.

A :class:`Reference` names another archived thing by an immutable pin
and records its own format version (``ref_version``) and the target's
schema version when the link was made, so either side can change format
without the other misreading it. Spec 0031 defines only the ``commit``
kind: the target is a source repo's URL and the pin is a full 40-hex
commit SHA, stored lowercase. The ``model-file``, ``pairing`` and
``produced`` kinds arrive with the specs that first use them; until
then they are refused.
"""

import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, field_validator

REFERENCE_VERSION = 1
"""The current ``ref_version``; bumped when the link format changes."""

FULL_SHA_RE = re.compile(r"[0-9a-f]{40}")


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


class Reference(BaseModel):
    """One pinned link to another archived object.

    Attributes:
        ref_version: This link's own format version.
        kind: What the target is; only ``commit`` in spec 0031.
        target: The target's id; for ``commit``, the source repo URL.
        pin: The immutable pin; for ``commit``, the lowercase 40-hex SHA.
        target_schema_version: The target's schema version when the
            link was made; for ``commit``, the ``sources.json``
            ``schema_version``.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    ref_version: int = REFERENCE_VERSION
    kind: Literal["commit"]
    target: str
    pin: str
    target_schema_version: int

    @field_validator("pin", mode="before")
    @classmethod
    def _full_lowercase_sha(cls, value: object) -> str:
        return normalize_full_sha(value)
