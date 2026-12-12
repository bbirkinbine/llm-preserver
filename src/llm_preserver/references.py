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
  Spec 0036 lets the target name a file of a produced version,
  ``@<namespace>/<name>/v<N>/<path>`` (:func:`parse_file_target`);
  :func:`split_model_file_target` stays hub-only.
* ``produced`` (spec 0036): the target is one admitted version,
  ``@<namespace>/<name>/v<N>``, the pin is the lowercase 64-hex SHA-256
  of that version's ``recipe/recipe.json``, and
  ``target_schema_version`` is that recipe's ``schema_version``.

The ``pairing`` kind arrives with the spec that first uses it; until
then it is refused.
"""

import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, ValidationInfo, field_validator

from llm_preserver.records import ID_COMPONENT_RE

REFERENCE_VERSION = 1
"""The current ``ref_version``; bumped when the link format changes."""

FULL_SHA_RE = re.compile(r"[0-9a-f]{40}")
SHA256_RE = re.compile(r"[0-9a-f]{64}")

_COMPONENT = ID_COMPONENT_RE.pattern
PRODUCED_VERSION_RE = re.compile(rf"@({_COMPONENT})/({_COMPONENT})/v([1-9][0-9]*)")
"""A ``produced`` target: ``@<namespace>/<name>/v<N>`` (``N`` from 1, no leading zero)."""

ReferenceKind = Literal["commit", "model-file", "produced"]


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
        raise ValueError("a SHA-256 pin must be a string")
    lowered = value.lower()
    if not SHA256_RE.fullmatch(lowered):
        raise ValueError("a model-file or produced pin must be a 64-hex SHA-256")
    return lowered


def _check_relative_path(path: str, target: str) -> None:
    if not path or any(segment in {"", ".", ".."} for segment in path.split("/")):
        raise ValueError(f"a model-file target needs a relative file path, got {target!r}")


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
    _check_relative_path(path, target)
    return f"{owner}/{repo}", path


def split_produced_version(target: str) -> tuple[str, int]:
    """Split a ``produced`` target ``@<namespace>/<name>/v<N>`` into ``(id, N)``.

    Raises:
        ValueError: Not ``@<namespace>/<name>/v<N>`` with valid id parts
            and ``N`` from 1 with no leading zero.
    """
    match = PRODUCED_VERSION_RE.fullmatch(target)
    if match is None:
        raise ValueError(f"a produced target must be @<namespace>/<name>/v<N>, got {target!r}")
    return f"@{match.group(1)}/{match.group(2)}", int(match.group(3))


def parse_file_target(target: str) -> tuple[str, str]:
    """Split any ``model-file`` target into ``(home, path)``.

    ``home`` is ``<owner>/<repo>`` for a hub model's file, or
    ``@<namespace>/<name>/v<N>`` for a file of a produced version
    (spec 0036 criterion 3).

    Raises:
        ValueError: Neither shape, or a path that is not relative.
    """
    if not target.startswith("@"):
        return split_model_file_target(target)
    parts = target.split("/", 3)
    if len(parts) < 4:
        raise ValueError(
            f"a produced model-file target must be @<namespace>/<name>/v<N>/<path>, got {target!r}"
        )
    home = "/".join(parts[:3])
    split_produced_version(home)
    _check_relative_path(parts[3], target)
    return home, parts[3]


class Reference(BaseModel):
    """One pinned link to another archived object.

    Attributes:
        ref_version: This link's own format version.
        kind: What the target is: ``commit``, ``model-file`` or ``produced``.
        target: The target's id; for ``commit``, the source repo URL;
            for ``model-file``, ``<owner>/<repo>/<path>`` or
            ``@<namespace>/<name>/v<N>/<path>``; for ``produced``,
            ``@<namespace>/<name>/v<N>``.
        pin: The immutable pin; for ``commit``, the lowercase 40-hex
            SHA; for ``model-file``, the lowercase 64-hex SHA-256; for
            ``produced``, the version recipe's lowercase 64-hex SHA-256.
        target_schema_version: The target's schema version when the
            link was made; for ``commit``, the ``sources.json``
            ``schema_version``; for ``model-file``, the record's
            ``record_schema_version``; for ``produced``, the recipe's
            ``schema_version``.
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
        kind = info.data.get("kind")
        if kind == "model-file":
            parse_file_target(value)
        elif kind == "produced":
            split_produced_version(value)
        return value

    @field_validator("pin", mode="before")
    @classmethod
    def _lowercase_pin(cls, value: object, info: ValidationInfo) -> str:
        if info.data.get("kind") in {"model-file", "produced"}:
            return normalize_sha256(value)
        return normalize_full_sha(value)
