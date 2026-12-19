"""``remove OWNER/REPO``: the hub half of the command (specs 0010, 0033, 0042).

Plans a hub model's removal, words each refusal at its exit code, and
prints the preview of a whole-model or pattern-scoped removal. The flags,
the confirmation and the deletion are ``remove_cmd``'s; a produced
version's half is ``remove_produced``.
"""

from collections import defaultdict
from pathlib import Path
from typing import NoReturn

import typer

from llm_preserver.archive import ArchiveError
from llm_preserver.cli.app import fail
from llm_preserver.cli.model_errors import reject_unknown_model, split_model_id
from llm_preserver.layout import UnmigratedArchiveError
from llm_preserver.pull_preflight import human_size
from llm_preserver.remove import (
    ModelNotFound,
    RemoveError,
    RemovePlan,
    RemoveUserError,
    plan_removal,
)
from llm_preserver.remove.models import LeftOutShards
from llm_preserver.remove.pairing_guard import PairedFilesError
from llm_preserver.remove.partly_paired_guard import PartlyPairedError
from llm_preserver.render import clean_text


def _echo(line: str) -> None:
    """Print one scrubbed line to stdout."""
    typer.echo(clean_text(line, single_line=True))


def print_whole_preview(plan: RemovePlan) -> None:
    _echo(plan.model_id)
    if plan.model_dir is None:
        _echo("  no archived model — only interrupted-pull staging leftovers")
        _echo(f"  staging leftovers: {plan.staging_dir}")
        _echo("clears the staging directory")
        return
    grouped: dict[str, list[int]] = defaultdict(lambda: [0, 0])  # [count, bytes]
    for planned in plan.files:
        fmt = planned.path.split("/", 1)[0] if "/" in planned.path else planned.path
        grouped[fmt][0] += 1
        grouped[fmt][1] += planned.size or 0
    for fmt in sorted(grouped):
        count, size = grouped[fmt]
        noun = "file" if count == 1 else "files"
        _echo(f"  {fmt}   {count} {noun}   {human_size(size)}")
    if not plan.record_readable:
        _echo("  (record missing or unreadable — file counts read from disk)")
    _echo(f"  staging leftovers: {plan.staging_dir if plan.staging_dir is not None else 'none'}")
    noun = "file" if len(plan.files) == 1 else "files"
    _echo(
        f"deletes {len(plan.files)} {noun} ({human_size(plan.total_size)}) and the model's record"
    )


def print_pattern_preview(plan: RemovePlan) -> None:
    count = len(plan.files)
    noun = "file" if count == 1 else "files"
    _echo(f"{plan.model_id} — removing {count} {noun} ({human_size(plan.total_size)}):")
    for planned in plan.files:
        flag = "  (unrecorded)" if planned.unrecorded else ""
        _echo(f"  {planned.path}   {human_size(planned.size or 0)}{flag}")
    removed = {planned.path for planned in plan.files if not planned.unrecorded}
    record = plan.record
    if record is None:  # pattern-mode plans always carry a record
        return
    kept = [
        entry.path
        for artifact in record.artifacts
        for entry in artifact.files
        if entry.path not in removed
    ]
    kept_str = ", ".join(kept) if kept else "(no other files)"
    _echo(f"kept: {kept_str}, the record")


def _refuse_paired(exc: PairedFilesError) -> NoReturn:
    """Refuse a removal of paired files (exit 2), one pairing per line."""
    _echo_err(f"error: refusing to remove: pairings reference files of {exc.model_id}")
    for owner_repo, pairing_id in exc.pairings:
        _echo_err(f"  pairing {owner_repo} {pairing_id}")
    _echo_err(
        "nothing was removed; a paired file stays until pairing retirement exists "
        "(see 'pair list'), so remove only files no pairing names"
    )
    raise typer.Exit(code=2) from exc


def _refuse_partly_paired(exc: PartlyPairedError) -> NoReturn:
    """Refuse removing shards a pairing leaves out of a set it uses (exit 2)."""
    _echo_err(f"error: refusing to remove: pairings leave out these shards of {exc.model_id}")
    for line in _left_out_lines(exc.left_out):
        _echo_err(line)
    _echo_err(
        "nothing was removed; each pairing uses other shards of the same set, and the tool "
        "cannot tell whether it needs these too. Check the pairing's note (see 'pair list'), "
        "then pass --allow-partly-paired to remove them"
    )
    raise typer.Exit(code=2) from exc


def _left_out_lines(left_out: list[LeftOutShards]) -> list[str]:
    """One line per pairing and shard, for the refusal and the preview."""
    return [
        f"  pairing {found.owner} {found.pairing_id} does not name {path}"
        for found in left_out
        for path in found.paths
    ]


def print_left_out(plan: RemovePlan) -> None:
    """Name the pairings a removal allowed by ``--allow-partly-paired`` may affect."""
    if plan.left_out:
        _echo("warning: pairings use other shards of the same set and may need these:")
        for line in _left_out_lines(plan.left_out):
            _echo(line)


def _echo_err(line: str) -> None:
    """Print one scrubbed line to stderr."""
    typer.echo(clean_text(line, single_line=True), err=True)


def plan_hub(
    path: Path, model_id: str, patterns: list[str], *, allow_partly_paired: bool
) -> RemovePlan:
    """Plan a hub model's removal, mapping each fault to its exit code."""
    split_model_id(model_id)  # exit 1 on a malformed id, before any path use
    try:
        return plan_removal(
            path, model_id, patterns or None, allow_partly_paired=allow_partly_paired
        )
    except ModelNotFound:
        raise reject_unknown_model(path, model_id) from None
    except PairedFilesError as exc:
        _refuse_paired(exc)
    except PartlyPairedError as exc:
        _refuse_partly_paired(exc)
    except (RemoveUserError, UnmigratedArchiveError) as exc:
        typer.echo(f"error: {clean_text(str(exc), single_line=True)}", err=True)
        raise typer.Exit(code=2) from exc
    except RemoveError as exc:
        raise fail(str(exc)) from exc
    except ArchiveError as exc:
        raise fail(str(exc)) from exc
