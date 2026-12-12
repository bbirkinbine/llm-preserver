"""Building blocks shared by the record models.

Split out of ``records.schema`` (spec 0030 pass 0) so ``FileEntry``
could move to ``records.file_entry`` without an import cycle: both
modules need the preserving base model, the hash patterns, the
tool-owned filenames, and the per-file vocabulary, and both import
them from here. ``records.schema`` re-exports the public names, so
existing imports are unchanged.
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict

RECORD_FILENAME = "model-record.json"
RENDERED_FILENAME = "MODEL-RECORD.md"
MANIFEST_FILENAME = "manifest-sha256.txt"
TOOL_OWNED_ROOT_FILENAMES = frozenset({RECORD_FILENAME, RENDERED_FILENAME, MANIFEST_FILENAME})
"""Root files the tool writes; reserved in ``FileEntry.path`` (spec
0010): a record claiming one as payload would make verify write a
manifest carrying a bogus digest line for itself, which
``sha256sum -c`` then fails forever. Only the exact root paths are
reserved — a nested file sharing the name is a different file."""

Provenance = Literal["verified", "hashed-locally", "unverified", "produced"]
"""How a file's hash was established; ``produced`` (schema v7, spec 0036)
marks a file the owner made and ``admit`` hashed from its archived copy."""
FileSource = Literal["original", "generated"]

_COMMIT_HASH_PATTERN = r"^[0-9a-fA-F]{40}$"
_SHA256_PATTERN = r"^[0-9a-fA-F]{64}$"


class _PreservingModel(BaseModel):
    """Base for record models: unknown fields survive load and re-save.

    A record written by a newer tool may carry fields this version
    does not know; dropping them on a read-modify-write cycle would be
    silent data destruction, so extras are kept and serialized back
    out (``extra="allow"``).
    """

    model_config = ConfigDict(extra="allow")
