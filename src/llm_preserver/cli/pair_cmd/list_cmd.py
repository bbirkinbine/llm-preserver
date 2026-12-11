"""``pair list [MODEL_ID] [ARCHIVE]``: recorded pairings, read locally (spec 0033 11).

Reads ``pairings/`` through the pairings index and never contacts the
network. Each pairing is shown with its engine, commit, files,
dependencies and state (``recorded`` until spec 0035 adds ``proven``),
then its launch line and note (spec 0034 criterion 5), each on one line.
A pairing this tool cannot read is listed with state ``unreadable`` (or
``newer``), not skipped. Each ``--json`` entry carries
``closure_incomplete`` (true, false, or null when ``sources.json``
cannot be read or the pairing cannot be); the text head line ends with
``closure incomplete`` when it is true.
"""

from pathlib import Path
from typing import Annotated

import typer

from llm_preserver.archive_marker import ArchiveError, require_readable_archive
from llm_preserver.cli.app import ArchivePath
from llm_preserver.cli.pair_cmd import pair_app
from llm_preserver.cli.sources_cmd.add import JsonOption
from llm_preserver.cli.sources_cmd.output import Outcome, run_command
from llm_preserver.pairings.index import IndexedPairing, UnreadablePairing, scan_pairings
from llm_preserver.pairings.paths import model_pairings_dir
from llm_preserver.sources.errors import SourceArchiveError, SourceUserError

SCHEMA = "llm-preserver.pair.list/1"


@pair_app.command("list")
def list_command(
    model_id: Annotated[
        str | None,
        typer.Argument(help="Only pairings filed under this model id (OWNER/REPO)."),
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
        entries = _entries(path, model_id)
        lines: list[str] = []
        for entry in entries:
            lines += _entry_lines(entry)
        scope = f" for {model_id}" if model_id else ""
        return Outcome(
            message=f"{len(entries)} pairing(s){scope}",
            data={"pairings": entries},
            lines=lines,
        )

    run_command(SCHEMA, json_output, body)


def _entries(root: Path, model_id: str | None) -> list[dict[str, object]]:
    if model_id is not None:
        _model_home(root, model_id)
    try:
        require_readable_archive(root)
    except ArchiveError as exc:
        raise SourceArchiveError(str(exc)) from exc
    found = scan_pairings(root, closure=True).scanned
    if model_id is not None:
        found = [entry for entry in found if entry.model_id.casefold() == model_id.casefold()]
    return [_entry(entry) for entry in found]


def _model_home(root: Path, model_id: str) -> Path:
    """``pairings/<owner>/<repo>``, checked before the archive (exit 2).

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
            "pairing": None,
            "error": found.error,
        }
    return {
        **entry,
        "state": "recorded",
        "closure_incomplete": found.closure_incomplete,
        "pairing": found.pairing.model_dump(mode="json"),
    }


def _entry_lines(entry: dict[str, object]) -> list[str]:
    head = f"{entry['model_id']}  {entry['id']}  {entry['state']}"
    if entry["closure_incomplete"] is True:
        head += "  closure incomplete"
    pairing = entry["pairing"]
    if not isinstance(pairing, dict):
        return [head, f"  {entry['error']}"]
    engine = pairing["engine"]
    lines = [head, f"  engine: {engine['target']} @ {engine['pin']}"]
    lines += [f"  depends: {ref['target']} @ {ref['pin']}" for ref in pairing["depends"]]
    lines += [f"  {paired['role']}: {paired['ref']['target']}" for paired in pairing["files"]]
    if pairing["launch"] is not None:
        lines.append(f"  launch: {pairing['launch']}")
    if pairing["note"] is not None:
        lines.append(f"  note: {pairing['note']}")
    return lines
