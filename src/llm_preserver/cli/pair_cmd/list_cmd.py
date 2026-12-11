"""``pair list [MODEL_ID] [ARCHIVE]``: recorded pairings, read locally (spec 0033 11).

Reads ``pairings/`` directly and never contacts the network. Each
pairing is shown with its engine, commit, files, dependencies and
state (``recorded`` until spec 0034 adds ``proven``). A pairing this
tool cannot read is listed with state ``unreadable`` (or ``newer``),
not skipped.
"""

from pathlib import Path
from typing import Annotated

import typer

from llm_preserver.archive_marker import ArchiveError, require_readable_archive
from llm_preserver.cli.app import ArchivePath
from llm_preserver.cli.pair_cmd import pair_app
from llm_preserver.cli.sources_cmd.add import JsonOption
from llm_preserver.cli.sources_cmd.output import Outcome, run_command
from llm_preserver.pairings.models import PairingNewerError, PairingReadError, load_pairing
from llm_preserver.pairings.paths import iter_pairing_dirs, model_pairings_dir, pairing_dirs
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
    scoped = None if model_id is None else (model_id, _model_home(root, model_id))
    try:
        require_readable_archive(root)
    except ArchiveError as exc:
        raise SourceArchiveError(str(exc)) from exc
    if scoped is None:
        found = iter_pairing_dirs(root)
    else:
        found = [(scoped[0], directory) for directory in pairing_dirs(scoped[1])]
    return [_entry(owner_repo, directory) for owner_repo, directory in found]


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


def _entry(model_id: str, directory: Path) -> dict[str, object]:
    entry: dict[str, object] = {"path": str(directory), "model_id": model_id, "id": directory.name}
    try:
        pairing = load_pairing(directory)
    except PairingNewerError as exc:
        return {**entry, "state": "newer", "pairing": None, "error": str(exc)}
    except PairingReadError as exc:
        return {**entry, "state": "unreadable", "pairing": None, "error": str(exc)}
    return {**entry, "state": "recorded", "pairing": pairing.model_dump(mode="json")}


def _entry_lines(entry: dict[str, object]) -> list[str]:
    head = f"{entry['model_id']}  {entry['id']}  {entry['state']}"
    pairing = entry["pairing"]
    if not isinstance(pairing, dict):
        return [head, f"  {entry['error']}"]
    engine = pairing["engine"]
    lines = [head, f"  engine: {engine['target']} @ {engine['pin']}"]
    lines += [f"  depends: {ref['target']} @ {ref['pin']}" for ref in pairing["depends"]]
    lines += [f"  {paired['role']}: {paired['ref']['target']}" for paired in pairing["files"]]
    if pairing["launch"] is not None:
        lines.append(f"  launch: {pairing['launch']}")
    return lines
