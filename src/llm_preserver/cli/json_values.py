"""The JSON values ``status``, ``show``, ``verify`` and ``pair list`` share.

One builder per value, so a model's shard sets or a pairing never differ by
command. The key names are published (ADR 0005): see spec 0041 "JSON
fields" and ``docs/json-output.md``. None stands for "not known", an empty list for
"read, and there is none".
"""

from collections.abc import Sequence
from pathlib import Path

from llm_preserver.archive import ModelSummary
from llm_preserver.coverage import ShardSet, shard_sets_of
from llm_preserver.envelope import Stored
from llm_preserver.pairings.index import IndexedPairing, PairingIndex, UnreadablePairing
from llm_preserver.pairings.naming import naming_of, note_of
from llm_preserver.pairings.partly_paired import PartlyPairedSet, partly_paired_of
from llm_preserver.pairings.result_history import ResultHistory
from llm_preserver.records import ModelRecord

NOT_CHECKED = "not-checked"
"""``integrity`` in ``status`` and ``show``: neither checks a payload file."""


def record_facts(
    summary: ModelSummary,
    index: PairingIndex | None,
    home: str,
    shard_sets: Sequence[ShardSet] | None = None,
) -> dict[str, object]:
    """``record_problems``, ``shard_sets`` and ``acquisition_scope`` of one record.

    Args:
        summary: The model's or version's inventory summary.
        index: The archive's pairings, or None when they could not be read.
        home: The model id, or ``@NAMESPACE/NAME/v<N>`` (not the summary's
            ``@NAMESPACE/NAME v<N>`` label).
        shard_sets: The record's sets when the caller has already derived
            them; None derives them here, which reads one payload header
            or index per set.

    Returns:
        The three keys; the last two are None when no record could be read.
    """
    if summary.record is None or summary.model_dir is None:
        shard_sets = None
    elif shard_sets is None:
        shard_sets = shard_sets_of(summary.record, summary.model_dir)
    return {
        "record_problems": record_problems(summary),
        "shard_sets": None if shard_sets is None else shard_sets_json(shard_sets, index, home),
        "acquisition_scope": None if summary.record is None else scope_json(summary.record),
    }


def record_problems(summary: ModelSummary) -> list[str]:
    """What is wrong with the record itself, as fixed words.

    A produced version keeps its input licenses in its recipe, so it never
    reads ``no-license``.
    """
    produced = summary.record is not None and summary.record.produced is not None
    flags = (
        ("no-record", summary.missing_record),
        ("record-unreadable", summary.record_error),
        ("newer-record-schema", summary.newer_record_schema),
        ("no-license", summary.missing_license and not produced),
        ("missing-checksums", summary.missing_checksums),
    )
    return [word for word, present in flags if present]


def shard_sets_json(
    shard_sets: Sequence[ShardSet], index: PairingIndex | None, home: str
) -> list[dict[str, object]]:
    """Every set, complete ones included; ``missing`` lists file names."""
    return [
        {
            "name": shard_set.name,
            "state": shard_set.state,
            "source": shard_set.source,
            "required": shard_set.required,
            "archived": shard_set.archived,
            "missing": list(shard_set.missing),
            "names_disagree": shard_set.names_disagree,
            "note": shard_set.note,
            "named_by": _named_by(index, home, shard_set),
        }
        for shard_set in shard_sets
    ]


def _named_by(
    index: PairingIndex | None, home: str, shard_set: ShardSet
) -> list[dict[str, object]] | None:
    """The pairings naming a set; None when there may be one that could not be read."""
    naming = naming_of(index, home, shard_set)
    if not naming.pairings and not naming.all_read:
        return None
    return [
        {"model_id": entry.model_id, "id": entry.id, "note": Stored(note_of(entry))}
        for entry in naming.pairings
    ]


def scope_json(record: ModelRecord) -> list[dict[str, object]]:
    """One acquisition scope per artifact, in record order."""
    unknown = "unknown" if record.produced is None else "not-applicable"
    return [
        {
            "format": artifact.format,
            "quantization": artifact.quantization,
            "source_repo": artifact.source_repo,
            "scope": unknown if held is None else held.scope,
            "revision": None if held is None else held.revision,
        }
        for artifact in record.artifacts
        for held in (artifact.acquisition_scope,)
    ]


def pairing_entry(found: IndexedPairing | UnreadablePairing) -> dict[str, object]:
    """One pairing, whole; one this tool cannot read says why in ``error``."""
    entry: dict[str, object] = {
        "path": str(found.path.absolute()),
        "model_id": found.model_id,
        "id": found.id,
    }
    if isinstance(found, UnreadablePairing):
        return {
            **entry,
            "state": "newer" if found.newer else "unreadable",
            "closure_incomplete": None,
            "tests": None,
            "pairing": None,
            "error": found.error,
        }
    return {
        **entry,
        "state": found.tests.state,
        "closure_incomplete": found.closure_incomplete,
        "tests": tests_json(found.tests),
        "pairing": found.pairing.model_dump(mode="json"),
    }


def shown_pairing(
    found: IndexedPairing | UnreadablePairing, home: str, shard_sets: Sequence[ShardSet] | None
) -> dict[str, object]:
    """A pairing as ``show`` gives it: with what it leaves out of ``home``'s shard sets.

    Args:
        found: The pairing.
        home: The shown hub model, or ``@NAMESPACE/NAME/v<N>``.
        shard_sets: ``home``'s shard sets; None when its record cannot be read.
    """
    sets = None
    if isinstance(found, IndexedPairing) and shard_sets is not None:
        sets = partly_paired_json(partly_paired_of(home, found.paths_in(home), shard_sets))
    return {**pairing_entry(found), "partly_paired_sets": sets}


def partly_paired_json(sets: Sequence[PartlyPairedSet]) -> list[dict[str, object]]:
    """Every shard set a pairing names only in part, with the shards it leaves out."""
    return [
        {
            "model_id": partly.model_id,
            "name": partly.name,
            "required": partly.required,
            "named": partly.named,
            "not_named": [
                {"path": shard.path, "archived": shard.archived} for shard in partly.not_named
            ],
        }
        for partly in sets
    ]


def tests_json(history: ResultHistory) -> dict[str, object]:
    """A readable pairing's test results: how many, the latest, the unreadable files."""
    latest: dict[str, object] | None = None
    if history.latest is not None:
        result = history.latest.result
        latest = {
            "file": history.latest.file,
            "started_at": result.model_dump(mode="json", include={"started_at"})["started_at"],
            "outcome": result.outcome,
        }
    return {"count": history.count, "latest": latest, "unreadable": list(history.unreadable)}


def archive_path(path: Path) -> str:
    """The archive root as every document names it."""
    return str(path.absolute())
