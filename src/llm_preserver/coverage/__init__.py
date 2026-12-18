"""Shard-set coverage: does a record hold every shard each weight set needs?

Separate from integrity (spec 0041): a record can be fully intact and
still name 8 of a quant's 9 shards. Coverage is derived offline from the
record plus one bounded metadata read per set, and is only ever an
advisory.

Split into ``models`` (the result type and limits), ``gguf_header`` and
``safetensors_index`` (one bounded reader each, for untrusted hub files),
and ``derive`` (from a record to its sets).
"""

from llm_preserver.coverage.derive import shard_sets_of
from llm_preserver.coverage.models import MetadataError, ShardSet

__all__ = ["MetadataError", "ShardSet", "shard_sets_of"]
