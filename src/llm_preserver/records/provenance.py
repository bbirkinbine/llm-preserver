"""Artifact-level provenance, derived from the per-file flags.

Split out of ``records.schema`` (spec 0027) to keep that module under
the 300-line cap as ``FileEntry`` grows its superseded-copy fields.
"""

from collections.abc import Sequence

from llm_preserver.records.schema import FileEntry, Provenance


def derive_artifact_provenance(files: Sequence[FileEntry]) -> Provenance:
    """Derive an artifact's provenance from its per-file flags.

    ``verified`` iff every file was independently verified against a
    hub-declared hash; any other file state (hashed-locally, unknown)
    demotes the artifact to ``hashed-locally``. This keeps ``verified``
    strictly honest while a hash-less README cannot pretend the weights
    were never checked — per-file flags carry the detail (spec 0003).

    Args:
        files: The artifact's file entries.

    Returns:
        The artifact-level provenance flag.
    """
    if files and all(entry.provenance == "verified" for entry in files):
        return "verified"
    return "hashed-locally"
