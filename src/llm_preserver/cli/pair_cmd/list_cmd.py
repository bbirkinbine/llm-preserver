"""``pair list [MODEL_ID] [ARCHIVE]``: recorded pairings, read locally (spec 0033 11).

Reads ``pairings/`` through the pairings index and never contacts the
network. Each pairing is shown with its engine, commit, files,
dependencies and state (``proven`` when any readable test result
passed, else ``recorded``; spec 0035 criteria 11, 12), its latest test
(``last test: ...``, as ``show`` prints it), then its launch line and
note (spec 0034 criterion 5), each on one line. A pairing this tool
cannot read is listed with state ``unreadable`` (or ``newer``), not
skipped. Each ``--json`` entry carries ``closure_incomplete`` (true,
false, or null when ``sources.json`` cannot be read or the pairing
cannot be) and ``tests``: ``{count, latest: {file, started_at, outcome}
| null, unreadable: [...]}``, where ``count`` counts readable results
only, or null for a pairing this tool cannot read. The text head line
ends with ``closure incomplete`` when it is true.
"""

from pathlib import Path
from typing import Annotated

import typer

from llm_preserver.archive_marker import ArchiveError, require_readable_archive
from llm_preserver.cli.app import ArchivePath
from llm_preserver.cli.pair_cmd import pair_app
from llm_preserver.cli.sources_cmd.add import JsonOption
from llm_preserver.cli.sources_cmd.output import Outcome, run_command
from llm_preserver.cli.status_sources import last_test_line
from llm_preserver.pairings.index import IndexedPairing, UnreadablePairing, scan_pairings
from llm_preserver.pairings.paths import model_pairings_dir
from llm_preserver.pairings.result_history import ResultHistory
from llm_preserver.sources.errors import SourceArchiveError, SourceUserError

SCHEMA = "llm-preserver.pair.list/1"


@pair_app.command("list")
def list_command(
    model_id: Annotated[
        str | None,
        typer.Argument(
            help="Only pairings filed under this model id (OWNER/REPO or @NAMESPACE/NAME)."
        ),
    ] = None,
    *,
    path: ArchivePath,
    json_output: JsonOption = False,
) -> None:
    """List recorded pairings; never contacts the network.

    One positional argument is read as MODEL_ID, not as the archive.
    To list every pairing in an archive, give no positional and set
    LLM_PRESERVER_ARCHIVE to the archive path.
    """

    def body() -> Outcome:
        found = _found(path, model_id)
        entries = [_entry(entry) for entry in found]
        lines: list[str] = []
        for entry, source in zip(entries, found, strict=True):
            lines += _entry_lines(entry, source)
        scope = f" for {model_id}" if model_id else ""
        return Outcome(
            message=f"{len(entries)} pairing(s){scope}",
            data={"pairings": entries},
            lines=lines,
        )

    run_command(SCHEMA, json_output, body)


def _found(root: Path, model_id: str | None) -> list[IndexedPairing | UnreadablePairing]:
    if model_id is not None:
        _model_home(root, model_id)
    try:
        require_readable_archive(root)
    except ArchiveError as exc:
        raise SourceArchiveError(str(exc)) from exc
    found = scan_pairings(root, closure=True, tests=True).scanned
    if model_id is not None:
        found = [entry for entry in found if entry.model_id.casefold() == model_id.casefold()]
    return found


def _model_home(root: Path, model_id: str) -> Path:
    """``pairings/<owner>/<repo>`` (or ``@NS/NAME``), checked before the archive (exit 2).

    A lone positional is MODEL_ID, so an archive path given alone lands
    here; say how to list a whole archive instead.
    """
    try:
        return model_pairings_dir(root, model_id)
    except ValueError as exc:
        raise SourceUserError(
            f"{exc}; a single positional is read as MODEL_ID. To list every pairing "
            "in an archive, set LLM_PRESERVER_ARCHIVE and give no positional"
        ) from exc


def _entry(found: IndexedPairing | UnreadablePairing) -> dict[str, object]:
    entry: dict[str, object] = {"path": str(found.path), "model_id": found.model_id, "id": found.id}
    if isinstance(found, UnreadablePairing):
        state = "newer" if found.newer else "unreadable"
        return {
            **entry,
            "state": state,
            "closure_incomplete": None,
            "tests": None,
            "pairing": None,
            "error": found.error,
        }
    return {
        **entry,
        "state": found.tests.state,
        "closure_incomplete": found.closure_incomplete,
        "tests": _tests(found.tests),
        "pairing": found.pairing.model_dump(mode="json"),
    }


def _tests(history: ResultHistory) -> dict[str, object]:
    """The ``--json`` ``tests`` value of a readable pairing."""
    latest: dict[str, object] | None = None
    if history.latest is not None:
        result = history.latest.result
        latest = {
            "file": history.latest.file,
            "started_at": result.model_dump(mode="json", include={"started_at"})["started_at"],
            "outcome": result.outcome,
        }
    return {"count": history.count, "latest": latest, "unreadable": list(history.unreadable)}


def _entry_lines(entry: dict[str, object], found: IndexedPairing | UnreadablePairing) -> list[str]:
    head = f"{entry['model_id']}  {entry['id']}  {entry['state']}"
    if entry["closure_incomplete"] is True:
        head += "  closure incomplete"
    pairing = entry["pairing"]
    if not isinstance(pairing, dict):
        return [head, f"  {entry['error']}"]
    engine = pairing["engine"]
    lines = [head]
    if isinstance(found, IndexedPairing):
        lines.append(f"  {last_test_line(found.tests)}")
    lines.append(f"  engine: {engine['target']} @ {engine['pin']}")
    lines += [f"  depends: {ref['target']} @ {ref['pin']}" for ref in pairing["depends"]]
    lines += [f"  {paired['role']}: {paired['ref']['target']}" for paired in pairing["files"]]
    if pairing["launch"] is not None:
        lines.append(f"  launch: {pairing['launch']}")
    if pairing["note"] is not None:
        lines.append(f"  note: {pairing['note']}")
    return lines
