"""A checked ``admit --input`` and the licenses it carries (spec 0036 criteria 3, 14).

Shared by the hub-input checks (:mod:`.input_checks`) and the
produced-input checks (:mod:`.chain_inputs`).
"""

from dataclasses import dataclass

from llm_preserver.references import Reference

from .recipe import RecipeInput, RecipeLicense


@dataclass(frozen=True)
class CheckedInput:
    """An ``--input`` that passed every check.

    Attributes:
        target: The ``model-file`` reference target: ``OWNER/REPO/PATH``,
            or ``@NAMESPACE/NAME/v<N>/PATH`` for a produced version's file.
        sha256: The SHA-256 its record holds, lowercase.
        record_schema_version: The record's ``record_schema_version``.
        licenses: The licenses this input carries into the recipe: its
            model's, or a produced version's recipe licenses marked
            ``via`` that version.
        version: For a produced version's file, that version's
            ``produced`` reference; None for a hub file.
    """

    target: str
    sha256: str
    record_schema_version: int
    licenses: tuple[RecipeLicense, ...] = ()
    version: Reference | None = None

    def recipe_input(self) -> RecipeInput:
        """The recipe's pinned ``model-file`` reference for this input."""
        return RecipeInput(
            file=Reference(
                kind="model-file",
                target=self.target,
                pin=self.sha256,
                target_schema_version=self.record_schema_version,
            ),
            version=self.version,
        )


def input_licenses(inputs: list[CheckedInput]) -> list[RecipeLicense]:
    """Every input's licenses, once each (ADR 0006 rule 6; carried, never judged).

    A hub input contributes its model's license as its record states it;
    a produced input, its version's recipe licenses marked ``via`` it.
    """
    seen: dict[tuple[str, str | None, str | None], RecipeLicense] = {}
    for found in inputs:
        for lic in found.licenses:
            seen.setdefault((lic.model_id, lic.license, lic.via), lic)
    return list(seen.values())
