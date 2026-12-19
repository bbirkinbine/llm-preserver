"""The objects inside a ``verify --json`` document (spec 0041 "JSON fields").

A section's keys are always all there; those a run did not reach, or could
not check, are null.
"""

from pathlib import Path

from llm_preserver.archive import ModelSummary, summarize_model_dir, summarize_record
from llm_preserver.cli.json_values import partly_paired_json, record_facts
from llm_preserver.cli.verify_cmd.section import Section, integrity
from llm_preserver.model_scan import StagingLeftover
from llm_preserver.pairings.index import PairingIndex
from llm_preserver.produced.ids import ProducedId
from llm_preserver.produced.walk import version_label
from llm_preserver.verify import ModelVerifyResult
from llm_preserver.verify.models import Problem
from llm_preserver.verify.pairings import PairingCheck, PairingsReport
from llm_preserver.verify.produced import ProducedReport, VersionCheck
from llm_preserver.verify.sources import SourceCheck, SourcesReport


def model_item(
    root: Path, result: ModelVerifyResult, index: PairingIndex | None
) -> dict[str, object]:
    """One hub model: its integrity, its layout, and every finding."""
    model_dir = root / "models" / result.model_id
    summary: ModelSummary
    if result.record is None:
        summary = summarize_model_dir(model_dir, result.model_id)
    else:
        summary = summarize_record(result.model_id, result.record, model_dir)
    return {
        "model_id": result.model_id,
        "path": str(model_dir),
        "integrity": result.state,
        "layout": result.layout,
        "offending_repo": result.offending_repo,
        "problems": [
            {"path": problem.path, "detail": problem.detail} for problem in result.problems
        ],
        "unhashed": result.unhashed,
        "unrecorded": result.unrecorded,
        "manifest_regenerated": result.manifest_regenerated,
        "manifest_error": result.manifest_error,
        **record_facts(summary, index, result.model_id, result.shard_sets),
    }


def version_item(check: VersionCheck, quick: bool, index: PairingIndex | None) -> dict[str, object]:
    """One produced version, with the record facts ``status`` gives it."""
    label = version_label(ProducedId.parse(check.id), check.version)
    home = f"{check.id}/v{check.version}"
    if check.record is None:
        facts = record_facts(summarize_model_dir(check.path, label), index, home)
    else:
        summary = summarize_record(label, check.record, check.path)
        facts = record_facts(summary, index, home, check.shard_sets)
    return {
        "model_id": check.id,
        "version": check.version,
        "path": str(check.path),
        "integrity": integrity(check.problems, check.unchecked, newer=check.newer, quick=quick),
        "problems": _problems(check.problems),
        "unchecked": check.unchecked,
        "notes": check.notes,
        **facts,
    }


def source_item(check: SourceCheck, quick: bool) -> dict[str, object]:
    """One engine source and its pins."""
    return {
        "url": check.url,
        "path": check.path,
        "integrity": integrity(check.problems, check.unchecked, quick=quick),
        "pin_count": check.pins,
        "problems": [{"pin": problem.pin, "detail": problem.detail} for problem in check.problems],
        "unchecked": check.unchecked,
        "unrecorded_pins": check.unrecorded_pins,
        "partial_pins": [
            {"sha": sha, "unresolved_count": count} for sha, count in check.partial_pins
        ],
    }


def pairing_item(check: PairingCheck) -> dict[str, object]:
    """One pairing directory. No pairing check hashes payload, so a quick run skips nothing."""
    partly = check.partly_paired
    return {
        "model_id": check.model_id,
        "id": check.id,
        "path": str(check.path),
        "integrity": integrity(check.problems, check.unchecked, newer=check.newer),
        "problems": _problems(check.problems),
        "unchecked": check.unchecked,
        "closure_incomplete": check.closure_incomplete,
        "notes": check.notes,
        "partly_paired_sets": None
        if partly is None or partly.unread
        else partly_paired_json(partly.sets),
    }


def _problems(problems: list[Problem]) -> list[dict[str, object]]:
    return [{"path": problem.path, "detail": problem.detail} for problem in problems]


def staging_item(left: StagingLeftover) -> dict[str, object]:
    """One abandoned download."""
    return {
        "model_id": left.model_id,
        "path": str(left.path.absolute()),
        "total_bytes": left.total_bytes,
        "file_count": left.file_count,
    }


def partial(key: str, seen: list[dict[str, object]], unknown: str) -> dict[str, object]:
    """A section still running: what was checked so far under ``key``, the rest null."""
    return {"error": None, key: seen, **dict.fromkeys(unknown.split())}


def produced_section(
    root: Path, section: Section[ProducedReport], quick: bool, index: PairingIndex | None
) -> dict[str, object]:
    """The whole ``produced`` object."""
    report = section.report
    if report is None:
        return {"error": section.error, "versions": None, "strays": None, "os_metadata": None}
    return {
        "error": None,
        "versions": [version_item(check, quick, index) for check in report.versions],
        "strays": [str(root / "models" / stray) for stray in report.strays],
        "os_metadata": [str(root / "models" / found) for found in report.metadata],
    }


def sources_section(section: Section[SourcesReport], quick: bool) -> dict[str, object]:
    """The whole ``engine_sources`` object."""
    report = section.report
    if report is None:
        return {"error": section.error, "sources": None, "undeclared": None}
    return {
        "error": None,
        "sources": [source_item(check, quick) for check in report.repos],
        "undeclared": report.undeclared,
    }


def pairings_section(section: Section[PairingsReport]) -> dict[str, object]:
    """The whole ``pairings`` object."""
    if section.report is None:
        return {"error": section.error, "pairings": None}
    return {"error": None, "pairings": [pairing_item(check) for check in section.report.pairings]}
