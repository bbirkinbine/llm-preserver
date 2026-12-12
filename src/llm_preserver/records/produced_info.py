"""The version block of a produced version's record (schema v7, spec 0036).

A produced version's ``model-record.json`` is a model record every
reader already understands, plus this block: which version of the
produced id it is, and the SHA-256 of its ``recipe/recipe.json``, which
is the version's identity with the number.
"""

from pydantic import Field

from llm_preserver.records.common import _SHA256_PATTERN, _PreservingModel


class ProducedInfo(_PreservingModel):
    """Which produced version a record describes.

    Attributes:
        version: The ``N`` of the version directory ``v<N>``; at least 1.
        recipe_sha256: SHA-256 of the version's canonical
            ``recipe/recipe.json`` bytes.
        recipe_schema_version: The recipe's ``schema_version``.
    """

    version: int = Field(ge=1)
    recipe_sha256: str = Field(pattern=_SHA256_PATTERN)
    recipe_schema_version: int = Field(ge=1)
