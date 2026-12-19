"""``show @NAMESPACE/NAME --json``: every version as data (spec 0041 criterion 12).

Each version carries its record and recipe as stored, its lineage tree with
the verdict the text prints, its shard sets, and the pairings using it. The
key names are published (ADR 0005): see the spec's "JSON fields" section
and ``docs/json-output.md``.
"""

from pathlib import Path

from llm_preserver.archive import summarize_model_dir
from llm_preserver.cli.json_values import (
    NOT_CHECKED,
    archive_path,
    record_facts,
    shown_pairing,
)
from llm_preserver.cli.pairing_marks import read_pairings
from llm_preserver.cli.read_result import ReadResult
from llm_preserver.cli.show_lineage import verdict_of
from llm_preserver.cli.show_produced import find_versions
from llm_preserver.coverage import ShardSet, shard_sets_of
from llm_preserver.envelope import Stored
from llm_preserver.pairings.index import PairingIndex
from llm_preserver.produced.chain_nodes import LineageNode, LineageTally
from llm_preserver.produced.chain_walk import HUB_VERIFIED, LineageWalker
from llm_preserver.produced.index import IndexedVersion, UnreadableVersion
from llm_preserver.produced.walk import version_label


def produced_result(path: Path, target: str) -> ReadResult:
    """The ``kind: produced`` document.

    Args:
        path: The archive root.
        target: The ``@NAMESPACE/NAME`` argument.

    Raises:
        ReadStop: Exit 1 for a malformed id or one the archive does not hold.
    """
    produced_id, entries = find_versions(path, target)
    model_id = str(produced_id)
    index, note = read_pairings(path)
    walker = LineageWalker(path)
    unread = None if index is None else index.unread_filed_under(model_id)
    return ReadResult(
        f"{model_id}: {len(entries)} version(s)",
        {
            "kind": "produced",
            "archive": archive_path(path),
            "model_id": model_id,
            "versions": [_version(entry, walker, index) for entry in entries],
            "unread_pairings": None
            if unread is None
            else [shown_pairing(entry, model_id, None) for entry in unread],
            "notes": [note] if note else [],
        },
    )


def _version(
    entry: IndexedVersion | UnreadableVersion, walker: LineageWalker, index: PairingIndex | None
) -> dict[str, object]:
    users = (
        None if index is None else index.referencing_version(str(entry.produced_id), entry.version)
    )
    label = version_label(entry.produced_id, entry.version)
    home = f"{entry.produced_id}/v{entry.version}"
    shard_sets: list[ShardSet] | None = None
    if isinstance(entry, IndexedVersion):
        shard_sets = shard_sets_of(entry.record, entry.path)
        state, error, contents = "readable", None, _contents(entry, walker)
    else:
        state = "newer" if entry.newer else "unreadable"
        error, contents = entry.error, dict.fromkeys(_CONTENTS)
    return {
        "version": entry.version,
        "path": str(entry.path.absolute()),
        "state": state,
        "error": error,
        "integrity": NOT_CHECKED,
        **record_facts(summarize_model_dir(entry.path, label), index, home, shard_sets),
        **contents,
        "pairings": None
        if users is None
        else [shown_pairing(user, home, shard_sets) for user in users],
    }


_CONTENTS = ("record", "recipe_sha256", "recipe", "lineage")
"""What :func:`_contents` returns; all null for a version that cannot be read."""


def _contents(entry: IndexedVersion, walker: LineageWalker) -> dict[str, object]:
    return {
        "record": Stored(entry.record.model_dump(mode="json")),
        "recipe_sha256": entry.recipe_sha256,
        "recipe": Stored(entry.recipe.model_dump(mode="json")),
        "lineage": _lineage(*walker.walk(entry)),
    }


def _lineage(top: LineageNode, tally: LineageTally) -> dict[str, object]:
    return {
        "verdict": verdict_of(tally),
        "steps": tally.steps,
        "roots": sorted(tally.roots),
        "unverified_roots": sorted(tally.unverified_roots),
        "problems": top.problems,
        "unchecked": top.unchecked,
        "inputs": [_input(child) for child in top.children],
    }


def _input(node: LineageNode) -> dict[str, object]:
    return {
        "kind": node.kind,
        "model_id": node.home,
        "version": node.version,
        "path": node.path,
        "hub_verified": None if node.state is None else node.state == HUB_VERIFIED,
        "provenance": node.provenance,
        "problems": node.problems,
        "unchecked": node.unchecked,
        "notes": node.notes,
        "see_above": node.see_above,
        "inputs": [_input(child) for child in node.children],
    }
