"""``status --json``: the archive's models and engine sources as data (spec 0041 criterion 12).

The same facts as the table and the engine section, read the same way, with
nothing rounded or worded. The key names are published (ADR 0005); they are
listed in the spec's "JSON fields" section and in ``docs/json-output.md``.
"""

import os
from pathlib import Path

from llm_preserver.archive import ModelSummary, inventory
from llm_preserver.cli.json_values import NOT_CHECKED, archive_path, record_facts, tests_json
from llm_preserver.cli.pairing_marks import PairingMark, pairing_mark, read_pairings
from llm_preserver.cli.read_result import ReadResult
from llm_preserver.cli.status_sources import is_missing
from llm_preserver.pairings.index import PairingIndex
from llm_preserver.produced.ids import ProducedId, version_dir
from llm_preserver.produced.walk import produced_summaries
from llm_preserver.sources.errors import SourceError
from llm_preserver.sources.listing import ListedSource, list_sources
from llm_preserver.sources.store import sources_root

SCHEMA = "llm-preserver.status/1"


def status_result(path: Path, *, models: bool, engines: bool) -> ReadResult:
    """The ``status`` document's message and data.

    Args:
        path: The archive root (already through the read gate).
        models: Report the models; False leaves ``models`` null.
        engines: Report the engine sources; False leaves them null.

    Returns:
        The result; exit 0, as ``status`` never judges what it lists.
    """
    root = path.absolute()
    index, note = read_pairings(path)
    data: dict[str, object] = {
        "archive": archive_path(path),
        "models": None,
        "engine_sources": None,
        "engine_sources_error": None,
        "notes": [note] if note else [],
    }
    said = []
    if models:
        summaries = inventory(path)
        produced = produced_summaries(path)
        held = {summary.model_id for summary in summaries}
        data["models"] = [_hub_model(root, summary, held, index) for summary in summaries] + [
            _produced_version(root, *entry, index) for entry in produced
        ]
        said.append(
            f"{len(summaries)} model(s), {len(produced)} produced version(s)"
            if summaries or produced
            else "archive is empty (no models)"
        )
    if engines:
        try:
            listed = list_sources(path).sources if os.path.lexists(sources_root(path)) else []
        except (SourceError, OSError) as exc:
            data["engine_sources_error"] = str(exc)
            said.append("engine sources could not be listed")
        else:
            data["engine_sources"] = [_source(source, index) for source in listed]
            said.append(f"{len(listed)} engine source(s)")
    return ReadResult(", ".join(said), data)


def _hub_model(
    root: Path, summary: ModelSummary, held: set[str], index: PairingIndex | None
) -> dict[str, object]:
    model_id = summary.model_id
    found = [] if index is None else index.referencing_model(model_id)
    mark = pairing_mark(index, model_id, found)
    facts = record_facts(summary, index, model_id)
    return _model(summary, model_id, None, root / "models" / model_id, held, facts, mark)


def _produced_version(
    root: Path,
    produced_id: ProducedId,
    version: int,
    summary: ModelSummary,
    index: PairingIndex | None,
) -> dict[str, object]:
    model_id = str(produced_id)
    found = [] if index is None else index.referencing_version(model_id, version)
    mark = pairing_mark(index, model_id, found)
    path = version_dir(root, produced_id, version)
    facts = record_facts(summary, index, f"{model_id}/v{version}")
    return _model(summary, model_id, version, path, set(), facts, mark)


def _model(
    summary: ModelSummary,
    model_id: str,
    version: int | None,
    path: Path,
    held: set[str],
    facts: dict[str, object],
    mark: PairingMark,
) -> dict[str, object]:
    known = summary.record is not None
    base = summary.base_model
    return {
        "model_id": model_id,
        "version": version,
        "path": str(path),
        "formats": summary.formats if known else None,
        "roles": summary.roles if known else None,
        "total_size_bytes": summary.total_size if known else None,
        "base_model": base,
        "base_model_archived": None if base is None else base in held,
        "integrity": NOT_CHECKED,
        **facts,
        "pairing": _pairing(mark),
    }


def _pairing(mark: PairingMark) -> dict[str, object]:
    latest, proven = mark.latest, mark.proven
    return {
        "state": mark.state,
        "latest": None
        if latest is None
        else {
            "model_id": latest.model_id,
            "id": latest.id,
            "state": latest.tests.state,
            "closure_incomplete": latest.closure_incomplete,
            "tests": tests_json(latest.tests),
        },
        "proven": None if proven is None else {"model_id": proven.model_id, "id": proven.id},
    }


def _source(source: ListedSource, index: PairingIndex | None) -> dict[str, object]:
    missing = is_missing(Path(source.path))
    return {
        "url": source.url,
        "path": source.path,
        "missing": missing,
        "size_bytes": None if missing else source.size_bytes,
        "last_synced_at": source.last_synced_at,
        "sync_failed_at": source.sync_failed_at,
        "pin_count": len(source.pins),
        "pairing_count": None if index is None else len(index.using_source(source.url)),
    }
