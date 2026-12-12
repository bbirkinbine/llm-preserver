"""``show TARGET``: one model's archive record, or one declared source's pins.

Moved out of ``archive_cmds`` at the 300-line rule (spec 0033). The
function is registered there, after ``init`` and ``status``, so the
command order in ``--help`` is unchanged.

A model id prints the record, the archived repos deriving from it, and
every pairing that references the model's files (spec 0033 criterion
8): its state (``proven`` or ``recorded``), its latest test result
(spec 0035 criterion 12), engine URL and commit, dependencies, and the
role each of this model's files plays. A URL (anything with ``://``) prints the source's
pins and the pairings using each instead (criterion 8a; see
:mod:`llm_preserver.cli.show_source`). A produced id
(``@NAMESPACE/NAME``) prints every version and its recipe instead (spec
0036 criterion 18; see :mod:`llm_preserver.cli.show_produced`). Reads
only; never writes.
"""

from pathlib import Path
from typing import Annotated

import typer
from pydantic import ValidationError

from llm_preserver.archive import (
    PRODUCED_PREFIX,
    ArchiveError,
    inventory,
    require_readable_archive,
)
from llm_preserver.cli.app import ArchivePath, fail
from llm_preserver.cli.show_produced import show_produced
from llm_preserver.cli.show_source import looks_like_url, show_source
from llm_preserver.cli.status_sources import NEWER, UNKNOWN, last_test_line, read_pairings
from llm_preserver.pairings.index import IndexedPairing
from llm_preserver.records import (
    ID_COMPONENT_RE,
    RECORD_FILENAME,
    RECORD_SCHEMA_VERSION,
    ModelRecord,
    load_record,
    peek_record_schema_version,
)
from llm_preserver.references import split_model_file_target
from llm_preserver.render import clean_text, render_model_record


def _validation_summary(exc: ValidationError) -> str:
    """Describe a ValidationError without echoing untrusted input values."""
    errors = exc.errors(include_input=False, include_url=False)
    if not errors:
        return "validation failed"
    loc = ".".join(str(part) for part in errors[0]["loc"]) or "<root>"
    return f"{len(errors)} validation error(s); first at {loc}: {errors[0]['msg']}"


def _load_model_record(path: Path, model_id: str) -> ModelRecord:
    """Load one model's record for `show`, mapping failures to exits."""
    creator, sep, model = model_id.partition("/")
    if not sep or not ID_COMPONENT_RE.fullmatch(creator) or not ID_COMPONENT_RE.fullmatch(model):
        raise fail(f"model id must look like <creator>/<model>, got {model_id!r}")
    model_dir = path / "models" / creator / model
    if not model_dir.is_dir():
        raise fail(f"no model directory for {model_id} in {path}")
    if not (model_dir / RECORD_FILENAME).is_file():
        raise fail(f"{model_id} has no {RECORD_FILENAME}")
    try:
        return load_record(model_dir)
    except ValidationError as exc:
        claimed = peek_record_schema_version(model_dir)
        hint = (
            f" (record_schema_version {claimed} is newer than this tool's {RECORD_SCHEMA_VERSION})"
            if claimed is not None and claimed > RECORD_SCHEMA_VERSION
            else ""
        )
        raise fail(f"record for {model_id} is invalid{hint}: {_validation_summary(exc)}") from exc
    except (ValueError, OSError) as exc:
        raise fail(f"record for {model_id} is unreadable: {exc}") from exc


def show(
    target: Annotated[
        str,
        typer.Argument(
            metavar="TARGET",
            help=(
                "A model id (<creator>/<model>), a produced id (@NAMESPACE/NAME), "
                "or a declared engine source URL."
            ),
        ),
    ],
    path: ArchivePath,
) -> None:
    """Print everything archived for one model, produced id (every version), or source URL."""
    try:
        require_readable_archive(path)
    except ArchiveError as exc:
        raise fail(str(exc)) from exc
    if looks_like_url(target):
        show_source(path, target)
        return
    if target.startswith(PRODUCED_PREFIX):
        show_produced(path, target)
        return
    record = _load_model_record(path, target)
    if record.record_schema_version > RECORD_SCHEMA_VERSION:
        typer.echo(
            f"warning: record schema {record.record_schema_version} is newer than this"
            f" tool's {RECORD_SCHEMA_VERSION}; fields it added are not shown",
            err=True,
        )
    typer.echo(render_model_record(record, file_header=False))
    _echo_derivatives(path, target)
    _echo_pairings(path, target)


def _echo_derivatives(path: Path, model_id: str) -> None:
    """Name the archived repos that declare ``model_id`` as their base.

    The record states lineage one way (this repo derives from that
    model); this is the other way, which only the archive as a whole
    knows. Together they answer "what forms of this model do I have"
    from one command — the question ADR 0003's flat layout took away
    from ``ls`` (spec 0017 criterion 7).
    """
    try:
        derived = [
            summary.model_id
            for summary in inventory(path)
            if summary.base_model == model_id and summary.model_id != model_id
        ]
    except ArchiveError:
        return
    if not derived:
        return
    typer.echo("Archived repos deriving from this one:")
    for child in sorted(derived):
        typer.echo(f"- {clean_text(child, single_line=True)}")


def _echo_pairings(path: Path, model_id: str) -> None:
    """List every pairing that references ``model_id``'s files, companions included.

    Derived by scanning ``pairings/`` (reverse links are never stored).
    A pairing filed under the model that cannot be read is listed as
    ``unknown (unreadable)``, a newer-schema one as ``newer pairing``.
    Prints nothing when no pairing references the model, plus a note
    when some pairings could not be read.
    """
    index, note = read_pairings(path)
    found = [] if index is None else index.referencing_model(model_id)
    unread = [] if index is None else index.unread_filed_under(model_id)
    if found or unread:
        typer.echo("Pairings referencing this model:")
        for entry in found:
            for line in _pairing_lines(entry, model_id):
                typer.echo(clean_text(line, single_line=True))
        for skipped in unread:
            state = NEWER if skipped.newer else f"{UNKNOWN} (unreadable)"
            line = f"- {skipped.model_id}/{skipped.id}  {state}"
            typer.echo(clean_text(line, single_line=True))
    if note:
        typer.echo(note)


def _pairing_lines(entry: IndexedPairing, model_id: str) -> list[str]:
    """One pairing: id and state, latest test, engine, dependencies, files by role."""
    state = entry.tests.state
    if entry.closure_incomplete:
        state += ", closure incomplete"
    pairing = entry.pairing
    lines = [
        f"- {entry.model_id}/{entry.id}  {state}",
        f"  {last_test_line(entry.tests)}",
        f"  engine: {pairing.engine.target} @ {pairing.engine.pin}",
    ]
    lines += [f"  depends: {ref.target} @ {ref.pin}" for ref in pairing.depends]
    for paired in pairing.files:
        owner, file_path = split_model_file_target(paired.ref.target)
        if owner.casefold() == model_id.casefold():
            lines.append(f"  {paired.role}: {file_path}")
    return lines
