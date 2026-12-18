"""Read ``split.count`` from a GGUF header, without reading the weights.

External references, retrieved 2026-12-18:

* Header layout and value-type numbers: ggml ``docs/gguf.md`` (MIT),
  https://raw.githubusercontent.com/ggml-org/ggml/master/docs/gguf.md.
  Little-endian: magic ``GGUF``, ``uint32`` version, ``uint64`` tensor
  count, ``uint64`` key count, then per key a string (``uint64`` length
  and bytes), a ``uint32`` value type and the value. An array is a
  ``uint32`` element type, a ``uint64`` length and the elements. Version 1
  used 32-bit counts; version 3 only added big-endian files, which nothing
  in the header marks (their version reads as a huge number here).
* ``split.count`` is a ``uint16``, and is 0 in a file merged from shards:
  llama.cpp (MIT),
  https://raw.githubusercontent.com/ggml-org/llama.cpp/master/tools/gguf-split/gguf-split.cpp

The file is untrusted hub data, so every length it states is checked
against what is left to read before it is used.
"""

import os
import struct
from pathlib import Path
from typing import BinaryIO

from llm_preserver.coverage.models import MetadataError

MAX_HEADER_BYTES = 64 * 1024 * 1024
"""The most header read while looking for the key.

A first shard holds the whole tokenizer before it: 5,762,837 bytes on the
measured one (spec 0041).
"""

_VERSIONS = (2, 3)
_SPLIT_COUNT = b"split.count"
_UINT16, _STRING, _ARRAY = 2, 8, 9
_FIXED_SIZES = {0: 1, 1: 1, 2: 2, 3: 2, 4: 4, 5: 4, 6: 4, 7: 1, 10: 8, 11: 8, 12: 8}
"""Bytes per value for every type that is not a string or an array."""


class _Header:
    """A file read forward only, never past ``limit`` bytes."""

    def __init__(self, file: BinaryIO) -> None:
        size = os.fstat(file.fileno()).st_size
        self._file = file
        self._limit = min(size, MAX_HEADER_BYTES)
        self._cut = (
            "the GGUF header ends early"
            if size <= MAX_HEADER_BYTES
            else f"the GGUF header is longer than {MAX_HEADER_BYTES} bytes or damaged"
        )
        self._at = 0

    def _advance(self, count: int) -> None:
        if count > self._limit - self._at:
            raise MetadataError(self._cut)
        self._at += count

    def take(self, count: int) -> bytes:
        self._advance(count)
        content = self._file.read(count)
        if len(content) != count:
            raise MetadataError(self._cut)
        return content

    def skip(self, count: int) -> None:
        self._advance(count)
        self._file.seek(count, os.SEEK_CUR)

    def uint16(self) -> int:
        return int(struct.unpack("<H", self.take(2))[0])

    def uint32(self) -> int:
        return int(struct.unpack("<I", self.take(4))[0])

    def uint64(self) -> int:
        return int(struct.unpack("<Q", self.take(8))[0])


def read_split_count(path: Path) -> int | None:
    """How many shards the set containing the GGUF file at ``path`` has.

    Args:
        path: A GGUF file, already checked to be a real file inside the
            archive.

    Returns:
        ``split.count``, or None when the header holds no such key or
        holds 0 (what a merged file is left with).

    Raises:
        MetadataError: The header cannot be used: not GGUF, big-endian,
            truncated, over :data:`MAX_HEADER_BYTES`, or malformed.
    """
    try:
        with path.open("rb") as file:
            return _find_split_count(_Header(file))
    except OSError as exc:
        raise MetadataError(f"the GGUF header cannot be read: {exc.strerror or exc}") from exc


def _find_split_count(header: _Header) -> int | None:
    if header.take(4) != b"GGUF":
        raise MetadataError("the file does not start with a GGUF header")
    version = header.uint32()
    if version not in _VERSIONS:
        raise MetadataError(f"GGUF version {version} is not one this tool reads")
    header.uint64()  # tensor count
    for _ in range(header.uint64()):
        length = header.uint64()
        # Only a key of the right length is worth reading into memory.
        wanted = length == len(_SPLIT_COUNT) and header.take(length) == _SPLIT_COUNT
        if length != len(_SPLIT_COUNT):
            header.skip(length)
        value_type = header.uint32()
        if not wanted:
            _skip_value(header, value_type)
        elif value_type == _UINT16:
            return header.uint16() or None
        else:
            raise MetadataError(f"split.count has value type {value_type}, not uint16")
    return None


def _skip_value(header: _Header, value_type: int) -> None:
    if value_type == _STRING:
        header.skip(header.uint64())
    elif value_type == _ARRAY:
        _skip_array(header)
    else:
        header.skip(_fixed_size(value_type))


def _skip_array(header: _Header) -> None:
    element_type = header.uint32()
    count = header.uint64()
    if element_type == _ARRAY:
        # Allowed by the format, but no model writes one, and following
        # nesting that a hostile file controls is not worth it.
        raise MetadataError("the GGUF header holds a nested array")
    if element_type == _STRING:
        for _ in range(count):
            header.skip(header.uint64())
    else:
        header.skip(count * _fixed_size(element_type))


def _fixed_size(value_type: int) -> int:
    size = _FIXED_SIZES.get(value_type)
    if size is None:
        raise MetadataError(f"the GGUF header holds unknown value type {value_type}")
    return size
