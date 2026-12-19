"""Archive-reading commands: init, status, show.

These commands never touch the network; they read (or create) the
archive on local disk only. ``show`` lives in
:mod:`llm_preserver.cli.show_cmd` and is registered here; the status
table's pairing column and engine-sources section live in
:mod:`llm_preserver.cli.pairing_marks` and
:mod:`llm_preserver.cli.status_sources` (spec 0033 criteria 8, 8a).
Produced versions (spec 0036) follow the hub models in the same table,
one row each, labelled ``@NAMESPACE/NAME v<N>``.
A model whose weight sets lack shards says so after its completeness flags
(spec 0041); that reads one shard's header or one index per set.
``status --json`` is built in :mod:`llm_preserver.cli.status_json`.
"""

import os
from pathlib import Path
from typing import Annotated

import typer

from llm_preserver.archive import (
    ArchiveError,
    ModelSummary,
    init_archive,
    inventory,
    require_readable_archive,
)
from llm_preserver.cli.app import ArchivePath, JsonOption, app, fail
from llm_preserver.cli.pairing_marks import pairing_cell, read_pairings, version_pairing_cell
from llm_preserver.cli.read_result import ReadResult, ReadStop, run_read
from llm_preserver.cli.shard_text import coverage_suffix
from llm_preserver.cli.show_cmd import show
from llm_preserver.cli.status_json import SCHEMA, status_result
from llm_preserver.cli.status_sources import engine_section
from llm_preserver.lineage import group_by_lineage
from llm_preserver.pairings.index import PairingIndex
from llm_preserver.produced.ids import ProducedId
from llm_preserver.produced.walk import produced_summaries
from llm_preserver.pull_preflight import human_size
from llm_preserver.render import clean_text


@app.command()
def init(path: ArchivePath) -> None:
    """Initialize an archive skeleton at PATH (idempotent)."""
    try:
        init_archive(path)
    except ArchiveError as exc:
        raise fail(str(exc)) from exc
    typer.echo(f"archive ready at {path}")
    if not os.environ.get("LLM_PRESERVER_ARCHIVE"):
        # POSIX `export` syntax on purpose — no shell detection; fish
        # etc. users translate. Absolute path so the hint survives cd.
        typer.echo(
            "hint: set LLM_PRESERVER_ARCHIVE to omit the archive path on"
            " future commands, e.g.\n"
            f'  export LLM_PRESERVER_ARCHIVE="{path.resolve()}"'
        )


def _roleless_cell(summary: ModelSummary) -> str:
    """Roles cell for a model with none: a visible "(no role)" bucket.

    Only for models with a readable record (spec 0003) — a missing or
    unreadable record means the roles are unknown, not absent.
    """
    return "-" if summary.missing_record or summary.record_error else "(no role)"


def _completeness(summary: ModelSummary) -> str:
    """Render a summary's completeness flags as a short cell."""
    problems = []
    if summary.missing_record:
        problems.append("no record")
    if summary.record_error:
        problems.append("record unreadable")
    if summary.newer_record_schema:
        problems.append("newer record schema")
    if summary.missing_license:
        problems.append("no license")
    if summary.missing_checksums:
        problems.append("missing checksums")
    return ", ".join(problems) if problems else "ok"


ModelsOnly = Annotated[
    bool,
    typer.Option(
        "--models",
        help="Show only the model table (skips the engine section and its size walk).",
    ),
]
EnginesOnly = Annotated[
    bool,
    typer.Option("--engines", help="Show only the engine-sources section."),
]


@app.command()
def status(
    path: ArchivePath,
    models: ModelsOnly = False,
    engines: EnginesOnly = False,
    json_output: JsonOption = False,
) -> None:
    """Print an inventory table of every model in the archive, then its engine sources.

    ``--models`` or ``--engines`` narrows the view to one half; both, like
    neither, show everything.
    """
    show_models = models or not engines
    show_engines = engines or not models

    def body() -> ReadResult:
        try:
            require_readable_archive(path)
            if json_output:
                return status_result(path, models=show_models, engines=show_engines)
            _print_status(path, show_models=show_models, show_engines=show_engines)
        except ArchiveError as exc:
            raise ReadStop(str(exc)) from exc
        return ReadResult()

    run_read(SCHEMA, json_output, body)


def _print_status(path: Path, *, show_models: bool, show_engines: bool) -> None:
    """The human report: the model table, then the engine section."""
    summaries = inventory(path) if show_models else []
    produced = produced_summaries(path) if show_models else []
    index, note = read_pairings(path)
    if show_models:
        if summaries or produced:
            for line in _model_table(summaries, produced, index):
                typer.echo(line)
        else:
            typer.echo("archive is empty (no models)")
        if note:
            typer.echo(note)
    if not show_engines:
        return
    section = engine_section(path, index)
    if section:
        if show_models:
            typer.echo("")
        for line in section:
            typer.echo(line)
    elif not show_models:
        typer.echo("no engine sources (this archive has no sources/)")


def _model_table(
    summaries: list[ModelSummary],
    produced: list[tuple[ProducedId, int, ModelSummary]],
    index: PairingIndex | None,
) -> list[str]:
    """The aligned model table: one row per model, not-archived bases, then produced versions."""
    # Grouped by declared lineage (spec 0017 criterion 7): ADR 0003
    # made every repo its own directory, so the relationship a nested
    # path used to state has to be stated here instead. A base the
    # archive does not hold gets a row of its own — "you have the
    # conversion, not the model" is the answer worth seeing. Its
    # pairing cell is "-": nothing archived means nothing to pair.
    rows: list[tuple[str, str, str, str, str, str]] = []
    for entry in group_by_lineage(summaries):
        indent = "  " if entry.depth else ""
        label = clean_text(entry.model_id, single_line=True)
        if not entry.archived or entry.summary is None:
            rows.append((f"({label})", "-", "-", "-", "not archived", "-"))
            continue
        summary = entry.summary
        rows.append(
            (
                indent + label,
                ",".join(summary.formats) or "-",
                ",".join(summary.roles) or _roleless_cell(summary),
                human_size(summary.total_size),
                _completeness(summary) + coverage_suffix(summary, index, summary.model_id),
                pairing_cell(index, summary.model_id),
            )
        )
    # A produced version's pairing cell counts the pairings using a file
    # of that version only (spec 0037 decision D2).
    rows += [
        (
            clean_text(summary.model_id, single_line=True),
            ",".join(summary.formats) or "-",
            ",".join(summary.roles) or _roleless_cell(summary),
            human_size(summary.total_size),
            _completeness(summary) + coverage_suffix(summary, index, f"{produced_id}/v{number}"),
            version_pairing_cell(index, str(produced_id), number),
        )
        for produced_id, number, summary in produced
    ]
    header = ("model", "formats", "roles", "size", "completeness", "pairing")
    widths = [max(len(row[i]) for row in [header, *rows]) for i in range(len(header))]
    return [
        "  ".join(cell.ljust(width) for cell, width in zip(row, widths, strict=True)).rstrip()
        for row in [header, *rows]
    ]


# Registered after init and status so ``--help`` keeps its command order.
app.command(name="show")(show)
