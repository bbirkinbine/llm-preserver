"""Small synthetic weight sets for the shard-coverage tests (spec 0041).

No model data is copied: every payload is a few header bytes and filler.

Format facts, all retrieved 2026-12-18 (spec 0041 ``## External
references``):

* GGUF header layout and value-type numbers: ggml ``docs/gguf.md`` (MIT),
  https://raw.githubusercontent.com/ggml-org/ggml/master/docs/gguf.md.
  Little-endian: magic ``GGUF``, ``uint32`` version 3, ``uint64`` tensor
  count, ``uint64`` key count, then per key a string (``uint64`` length
  and bytes), a ``uint32`` value type and the value.
* Split keys and their order (``split.no`` 0-based, then ``split.count``,
  both ``uint16``, then ``split.tensors.count`` ``int32``; the first shard
  writes the whole model metadata before them): llama.cpp (MIT),
  https://raw.githubusercontent.com/ggml-org/llama.cpp/master/tools/gguf-split/gguf-split.cpp
* Shard names ``%s-%05d-of-%05d.gguf``: llama.cpp (MIT),
  https://raw.githubusercontent.com/ggml-org/llama.cpp/master/src/llama.cpp
* Safetensors index, ``weight_map`` from parameter to shard file
  (Apache-2.0): https://huggingface.co/docs/transformers/main/en/big_models

Planned API used here, imported lazily per the ``*_shapes.py``
convention: ``llm_preserver.coverage.shard_sets_of(record, model_dir)``.
"""

import json
import struct
from collections.abc import Iterable, Mapping
from pathlib import Path

from migrate_shapes import build_directory, init_archive_dir

from llm_preserver.records import load_record

MODEL_ID = "acme/tiny-shards"

UINT8, UINT16, INT32, STRING, ARRAY = 0, 2, 5, 8, 9
"""GGUF value-type numbers (``gguf.md``, cited above)."""

MEASURED_TOKENS = 310_000
"""Enough tokens to put a first shard's split keys past byte 5,762,837.

That is the offset measured on a real first shard (spec 0041, criterion 3).
"""


def gguf_string(content: bytes) -> bytes:
    """A GGUF string: ``uint64`` length, then the bytes."""
    return struct.pack("<Q", len(content)) + content


def gguf_key(key: str, value_type: int, value: bytes) -> bytes:
    """One metadata pair; ``value`` is the already encoded value."""
    return gguf_string(key.encode()) + struct.pack("<I", value_type) + value


def gguf_header(pairs: Iterable[bytes], *, key_count: int | None = None) -> bytes:
    """A version 3 header holding ``pairs``; ``key_count`` overrides the stated count."""
    held = list(pairs)
    stated = len(held) if key_count is None else key_count
    return b"GGUF" + struct.pack("<IQQ", 3, 1, stated) + b"".join(held)


def split_pairs(number: int, count: int) -> list[bytes]:
    """The three split keys of shard ``number`` (1-based, as file names count)."""
    return [
        gguf_key("split.no", UINT16, struct.pack("<H", number - 1)),
        gguf_key("split.count", UINT16, struct.pack("<H", count)),
        gguf_key("split.tensors.count", INT32, struct.pack("<i", 100)),
    ]


def gguf_shard(number: int, count: int, *, tokens: int = 8, weights: int = 32) -> bytes:
    """Shard ``number`` of ``count``: header, then ``weights`` filler bytes.

    Shard 1 carries model metadata with a ``tokens``-long tokenizer array
    before its split keys; the others carry the split keys alone.
    """
    pairs = split_pairs(number, count)
    if number == 1:
        vocabulary = b"".join(gguf_string(b"token%06d" % i) for i in range(tokens))
        pairs = [
            gguf_key("general.architecture", STRING, gguf_string(b"llama")),
            gguf_key(
                "tokenizer.ggml.tokens", ARRAY, struct.pack("<IQ", STRING, tokens) + vocabulary
            ),
            *pairs,
        ]
    return gguf_header(pairs) + bytes([number % 256]) * weights


def shard_name(prefix: str, number: int, total: int, ext: str = ".gguf") -> str:
    """``<prefix>-NNNNN-of-NNNNN<ext>``, padded to five digits."""
    return f"{prefix}-{number:05d}-of-{total:05d}{ext}"


def gguf_set(prefix: str, count: int, archived: Iterable[int]) -> dict[str, bytes]:
    """Payloads for the ``archived`` shards (1-based) of a ``count``-shard GGUF set."""
    return {shard_name(prefix, n, count): gguf_shard(n, count) for n in archived}


def named_files(paths: Iterable[str]) -> dict[str, bytes]:
    """Payloads that hold no usable metadata, one distinct content per path."""
    return {path: b"weights of " + path.encode() for path in paths}


def index_file(shards: Iterable[str]) -> bytes:
    """A safetensors index whose ``weight_map`` names ``shards``, two parameters each."""
    weight_map = {
        f"layers.{i}.{part}": shard for i, shard in enumerate(shards) for part in ("weight", "bias")
    }
    return json.dumps({"metadata": {"total_size": 1}, "weight_map": weight_map}).encode()


def lay_model(
    tmp_path: Path, payloads: Mapping[str, bytes], *, fmt: str = "gguf", model_id: str = MODEL_ID
) -> Path:
    """A one-artifact model directory in a fresh archive, recording ``payloads``."""
    return build_directory(init_archive_dir(tmp_path), model_id, [(fmt, model_id, payloads)])


def sets_of(model_dir: Path) -> list:
    """``shard_sets_of`` for the record archived at ``model_dir``."""
    from llm_preserver.coverage import shard_sets_of

    return shard_sets_of(load_record(model_dir), model_dir)


def only_set(model_dir: Path):
    """The single shard set of the record at ``model_dir``."""
    found = sets_of(model_dir)
    assert len(found) == 1, found
    return found[0]


def facts(shard_set) -> tuple:
    """A set without its ``note``: name, state, source, required, archived, missing."""
    return (
        shard_set.name,
        shard_set.state,
        shard_set.source,
        shard_set.required,
        shard_set.archived,
        shard_set.missing,
    )
