"""``show --json`` for a hub model and for a declared engine source (spec 0041 criterion 12).

A produced id's document is in :mod:`llm_preserver.cli.show_produced_json`.
The key names are published (ADR 0005): see the spec's "JSON fields"
section and ``docs/json-output.md``.
"""

from pathlib import Path

from llm_preserver.archive import summarize_record
from llm_preserver.cli.json_values import (
    NOT_CHECKED,
    archive_path,
    record_facts,
    shown_pairing,
)
from llm_preserver.cli.pairing_marks import read_pairings
from llm_preserver.cli.read_result import ReadResult
from llm_preserver.cli.show_source import find_declared, uses_by_commit
from llm_preserver.cli.status_sources import is_missing
from llm_preserver.coverage import ShardSet, shard_sets_of
from llm_preserver.envelope import Stored
from llm_preserver.pairings.index import IndexedPairing, PairingIndex, UnreadablePairing
from llm_preserver.records import RECORD_SCHEMA_VERSION, ModelRecord
from llm_preserver.sources.errors import SourceError
from llm_preserver.sources.listing import listed_source

SCHEMA = "llm-preserver.show/1"


def model_result(
    path: Path, model_id: str, record: ModelRecord, derived: list[str] | None
) -> ReadResult:
    """The ``kind: model`` document.

    Args:
        path: The archive root.
        model_id: The model's ``<owner>/<repo>`` id.
        record: Its record, as read.
        derived: The archived repos declaring it as their base, or None
            when the archive could not be walked.
    """
    model_dir = path.absolute() / "models" / model_id
    shard_sets = shard_sets_of(record, model_dir)
    index, note = read_pairings(path)
    notes = [note] if note else []
    if record.record_schema_version > RECORD_SCHEMA_VERSION:
        notes.insert(
            0,
            f"record schema {record.record_schema_version} is newer than this"
            f" tool's {RECORD_SCHEMA_VERSION}",
        )
    return ReadResult(
        f"{model_id}: {len(record.artifacts)} artifact(s)",
        {
            "kind": "model",
            "archive": archive_path(path),
            "model_id": model_id,
            "path": str(model_dir),
            "integrity": NOT_CHECKED,
            **record_facts(
                summarize_record(model_id, record, model_dir), index, model_id, shard_sets
            ),
            "record": Stored(record.model_dump(mode="json")),
            "derived_models": derived,
            "pairings": _model_pairings(index, model_id, shard_sets),
            "notes": notes,
        },
    )


def _model_pairings(
    index: PairingIndex | None, model_id: str, shard_sets: list[ShardSet]
) -> list[dict[str, object]] | None:
    """Every pairing naming one of the model's files, then the unreadable ones filed under it."""
    if index is None:
        return None
    found: list[IndexedPairing | UnreadablePairing] = [
        *index.referencing_model(model_id),
        *index.unread_filed_under(model_id),
    ]
    return [shown_pairing(entry, model_id, shard_sets) for entry in found]


def source_result(root: Path, target: str) -> ReadResult:
    """The ``kind: source`` document for a declared engine source.

    Args:
        root: The archive root.
        target: The source URL as given.

    Raises:
        ReadStop: Exit 1 when the URL is refused or not declared, or
            ``sources.json`` cannot be read.
    """
    entry = find_declared(root, target)
    index, note = read_pairings(root)
    repo = root.absolute() / entry.path
    size: int | None = None
    size_error: str | None = None
    missing = is_missing(repo)
    try:
        listed = listed_source(root.absolute(), entry)
        size = None if missing else listed.size_bytes
    except (SourceError, OSError) as exc:
        size_error = str(exc)
    stored = entry.model_dump(mode="json")
    uses = None if index is None else uses_by_commit(index, entry.url)
    pinned = {pin.sha for pin in entry.pins}
    return ReadResult(
        f"{entry.url}: {len(entry.pins)} pin(s)",
        {
            "kind": "source",
            "archive": archive_path(root),
            "url": entry.url,
            "path": str(repo),
            "missing": missing,
            "size_bytes": size,
            "size_error": size_error,
            "added_at": stored["added_at"],
            "last_synced_at": stored["last_synced_at"],
            "last_sync_failure": stored["last_sync_failure"],
            "pins": [
                {**pin, "pairings": None if uses is None else _users(uses.get(pin["sha"], []))}
                for pin in stored["pins"]
            ],
            "unpinned_commits": None
            if uses is None
            else [
                {"sha": sha, "pairings": _users(users)}
                for sha, users in uses.items()
                if sha not in pinned
            ],
            "notes": [note] if note else [],
        },
    )


def _users(users: list[tuple[IndexedPairing, str]]) -> list[dict[str, object]]:
    return [
        {
            "model_id": found.model_id,
            "id": found.id,
            "role": role,
            "state": found.tests.state,
            "closure_incomplete": found.closure_incomplete,
        }
        for found, role in users
    ]
