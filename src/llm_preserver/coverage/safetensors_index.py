"""Read which shard files a ``*.safetensors.index.json`` requires.

External reference, retrieved 2026-12-18: ``weight_map`` maps each
parameter to the shard file that holds it (HF transformers,
https://huggingface.co/docs/transformers/main/en/big_models, Apache-2.0).
The loader joins those names to the index's own folder and refuses one
that leaves it (``get_checkpoint_shard_files`` in
https://raw.githubusercontent.com/huggingface/transformers/main/src/transformers/utils/hub.py,
Apache-2.0); so does this reader.
"""

import json
from pathlib import Path, PurePosixPath

from llm_preserver.coverage.models import MAX_SHARDS, MetadataError

INDEX_SUFFIX = ".safetensors.index.json"

MAX_INDEX_BYTES = 64 * 1024 * 1024
"""The largest index read; a real one measured 13,953,459 bytes (spec 0041)."""

_MAX_PATH = 4096
_MAX_NAME_BYTES = 255
"""Longest path, and longest single name, that common file systems hold."""


def read_required_files(path: Path) -> frozenset[str]:
    """The distinct shard files the index at ``path`` names.

    Args:
        path: The index, already checked to be a real file inside the
            archive.

    Returns:
        Their paths relative to the index's own folder.

    Raises:
        MetadataError: The index cannot be used: unreadable, over
            :data:`MAX_INDEX_BYTES`, not JSON of the expected shape, or
            naming a path that is outside its folder or that no file
            could have.
    """
    try:
        with path.open("rb") as file:
            content = file.read(MAX_INDEX_BYTES + 1)
    except OSError as exc:
        raise MetadataError(f"it cannot be read: {exc.strerror or exc}") from exc
    if len(content) > MAX_INDEX_BYTES:
        raise MetadataError(f"it is larger than {MAX_INDEX_BYTES} bytes")
    try:
        document = json.loads(content)
    except (ValueError, RecursionError) as exc:
        raise MetadataError("it is not valid JSON") from exc
    weight_map = document.get("weight_map") if isinstance(document, dict) else None
    if not isinstance(weight_map, dict) or not weight_map:
        raise MetadataError("it has no weight_map")
    names: set[str] = set()
    for value in weight_map.values():
        if not isinstance(value, str):
            raise MetadataError("its weight_map holds a value that is not a file name")
        names.add(value)
    if len(names) > MAX_SHARDS:
        raise MetadataError(f"it names more than {MAX_SHARDS} files")
    return frozenset(_inside_folder(name) for name in names)


def _inside_folder(name: str) -> str:
    # JSON can spell a lone surrogate, which no terminal or file system
    # takes, and a string of any length.
    try:
        parts = [part.encode() for part in name.split("/")]
    except UnicodeEncodeError as exc:
        raise MetadataError("it names a file with a name that is not valid text") from exc
    if "\0" in name:
        raise MetadataError("it names a file with a name that is not valid text")
    if len(name) > _MAX_PATH or any(len(part) > _MAX_NAME_BYTES for part in parts):
        raise MetadataError("it names a file with a name too long to exist")
    path = PurePosixPath(name)
    if path.is_absolute() or ".." in path.parts or not path.parts:
        raise MetadataError("it names a file outside its own folder")
    return str(path)
