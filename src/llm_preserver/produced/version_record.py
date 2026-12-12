"""A produced version's ``model-record.json`` (spec 0036 criterion 15).

One artifact per format directory used, every artifact and file marked
with provenance ``produced``, and the version block naming ``N`` and
the recipe SHA-256. Otherwise a model record every reader already
understands (files, sizes, SHA-256s).
"""

import datetime

from llm_preserver.records import ArtifactEntry, FileEntry, ModelRecord, ProducedInfo

from .checks import CheckedOutput
from .ids import ProducedId
from .recipe import Recipe
from .request import AdmittedOutput


def version_record(
    produced_id: ProducedId,
    number: int,
    recipe: Recipe,
    recipe_sha256: str,
    admitted: list[AdmittedOutput],
    outputs: list[CheckedOutput],
) -> ModelRecord:
    """The version's record: one artifact per format directory, all ``produced``.

    Args:
        produced_id: The id.
        number: The version's ``N``.
        recipe: The version's recipe.
        recipe_sha256: SHA-256 of the recipe's stored bytes.
        admitted: The outputs as hashed from the staged copies.
        outputs: The checked outputs, for each one's format directory.

    Returns:
        The record to save in the version directory.
    """
    today = datetime.datetime.now(datetime.UTC).date()
    formats = {output.path: output.format for output in outputs}
    artifacts = []
    for fmt in sorted(set(formats.values())):
        files = [
            FileEntry(
                path=item.path,
                sha256=item.sha256,
                size=item.size,
                source="original",
                provenance="produced",
            )
            for item in sorted(admitted, key=lambda item: item.path)
            if formats[item.path] == fmt
        ]
        artifacts.append(
            ArtifactEntry(format=fmt, download_date=today, provenance="produced", files=files)
        )
    return ModelRecord(
        name=produced_id.name,
        hub_id=str(produced_id),
        artifacts=artifacts,
        produced=ProducedInfo(
            version=number,
            recipe_sha256=recipe_sha256,
            recipe_schema_version=recipe.schema_version,
        ),
    )
