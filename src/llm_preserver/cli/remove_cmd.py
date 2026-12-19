"""The remove command (spec 0010): the archive's one deletion path.

Whole-model, pattern-scoped, or one produced version whole (spec 0036,
``--version``, in ``remove_produced``); always preview-then-confirm (the preview
is the only safety mechanism — there is no undo). ``--yes`` skips the
question, never the disclosure, so a script's log still records what
was deleted. Exit codes carry the scripting contract (0009 stance):
0 removed / declined, 1 archive/usage, 2 user-input (unknown model,
no-match pattern, unanswerable confirmation), 130 interrupted.
"""

import shlex
import sys
from pathlib import Path
from typing import Annotated, TextIO

import typer

from llm_preserver.cli.app import ArchivePath, app, fail
from llm_preserver.cli.remove_hub import (
    plan_hub,
    print_left_out,
    print_pattern_preview,
    print_whole_preview,
)
from llm_preserver.cli.remove_produced import (
    check_version_flags,
    plan_produced_removal,
    print_version_preview,
    version_result_line,
)
from llm_preserver.pull_preflight import human_size
from llm_preserver.remove import (
    RemoveError,
    RemovePlan,
    execute_removal,
)
from llm_preserver.render import clean_text


class _Progress:
    """Per-file removal lines on stderr, only when it is a terminal.

    The 0009 live-use lesson: silence during a slow delete (an archive
    on NFS) reads as a hang. Gating on ``isatty`` keeps a piped run's
    stdout byte-identical to a progress-free run, so script logs never
    change shape.
    """

    def __init__(self, stream: TextIO) -> None:
        self._stream = stream
        self._enabled = stream.isatty()

    def on_file(self, rel_path: str) -> None:
        """Announce one deleted file (no-op when stderr is not a TTY)."""
        if not self._enabled:
            return
        self._stream.write(f"removing {clean_text(rel_path, single_line=True)}\n")
        self._stream.flush()


def _print_preview(plan: RemovePlan) -> None:
    """Show exactly what a confirmed removal will delete."""
    if plan.version is not None:
        print_version_preview(plan)
    elif plan.whole_model:
        print_whole_preview(plan)
    else:
        print_pattern_preview(plan)
    print_left_out(plan)


def _result_line(plan: RemovePlan) -> str:
    """The audit-trail line printed after a completed removal."""
    if plan.version is not None:
        return version_result_line(plan)
    noun = "file" if len(plan.files) == 1 else "files"
    if not plan.whole_model:
        return (
            f"removed {len(plan.files)} {noun} ({human_size(plan.total_size)}) "
            f"from {plan.model_id}; record updated"
        )
    if plan.model_dir is None:
        return f"removed staging leftovers for {plan.model_id}"
    return f"removed {plan.model_id} ({len(plan.files)} {noun}, {human_size(plan.total_size)})"


def _rerun_command(
    model_id: str,
    archive_path: Path,
    include: list[str],
    version: int | None,
    *,
    allow_partly_paired: bool,
) -> str:
    """The paste-ready command that re-runs an interrupted removal.

    Absolute archive path (works from any directory), patterns scrubbed
    then shell-quoted so a glob cannot expand on paste. ``--yes`` never
    rides: the re-run earns its own preview and confirmation (0007).
    """
    parts = ["llm-preserver", "remove", model_id, str(archive_path.resolve())]
    for pattern in include:
        parts.extend(["--include", pattern])
    if version is not None:
        parts.extend(["--version", str(version)])
    if allow_partly_paired:
        parts.append("--allow-partly-paired")
    return " ".join(shlex.quote(clean_text(part, single_line=True)) for part in parts)


@app.command()
def remove(
    model_id: Annotated[
        str, typer.Argument(help="The <creator>/<model>, or @NAMESPACE/NAME, to remove.")
    ],
    path: ArchivePath,
    include: Annotated[
        list[str] | None,
        typer.Option(
            "--include",
            help="Remove only files matching this fnmatch pattern (repeatable). "
            "Matches the archived paths shown by 'show', not hub filenames.",
        ),
    ] = None,
    yes: Annotated[
        bool,
        typer.Option("--yes", help="Skip the confirmation prompt (scripted use)."),
    ] = False,
    version: Annotated[
        int | None,
        typer.Option(
            "--version",
            help="Remove this version N of a produced @NAMESPACE/NAME id, whole "
            "(record, recipe, files). Required for an @ id; refused for a hub id.",
        ),
    ] = None,
    allow_partly_paired: Annotated[
        bool,
        typer.Option(
            "--allow-partly-paired",
            help="Also remove a shard that a pairing using the rest of its set does not "
            "name. Refused without this, --yes included. A file a pairing names is always "
            "refused.",
        ),
    ] = False,
) -> None:
    """Delete a model, a pattern-scoped subset of its files, or one produced version."""
    patterns = list(include or [])
    check_version_flags(  # exit 2 on flag misuse
        model_id, version, patterns, allow_partly_paired=allow_partly_paired
    )
    if version is not None:
        plan = plan_produced_removal(path, model_id, version)
    else:
        plan = plan_hub(path, model_id, patterns, allow_partly_paired=allow_partly_paired)
    _confirm_and_remove(path, plan, patterns, yes=yes, allow_partly_paired=allow_partly_paired)


def _confirm_and_remove(
    path: Path, plan: RemovePlan, patterns: list[str], *, yes: bool, allow_partly_paired: bool
) -> None:
    """Preview, confirm unless ``yes``, then carry out the plan."""
    _print_preview(plan)

    if not yes:
        # This delete is irreversible, so a non-interactive run must opt
        # in explicitly (spec 0010): with no TTY and no --yes there is no
        # trustworthy answer — a piped or inherited 'y' must not stand in
        # for a human. Refuse up front naming the bypass, rather than act
        # on it or hang.
        if not sys.stdin.isatty():
            typer.echo(
                "error: refusing to remove without a confirmation; "
                "pass --yes for non-interactive use",
                err=True,
            )
            raise typer.Exit(code=2)
        try:
            confirmed = typer.confirm("Remove?")
        except typer.Abort:
            # Ctrl-C at an interactive prompt is a decline, not a fault:
            # nothing removed, exit 0 — the same as a typed 'n'.
            typer.echo("nothing removed")
            return
        if not confirmed:
            typer.echo("nothing removed")
            return

    progress = _Progress(sys.stderr)
    try:
        execute_removal(path, plan, on_file=progress.on_file)
    except KeyboardInterrupt:
        typer.echo(
            _rerun_command(
                plan.model_id,
                path,
                patterns,
                plan.version,
                allow_partly_paired=allow_partly_paired,
            )
        )
        raise typer.Exit(code=130) from None
    except RemoveError as exc:
        # A symlinked rewrite target refused mid-execute, or similar.
        raise fail(str(exc)) from exc
    except OSError as exc:
        # A read-only mount or a permission fault: fail with a specific
        # message, not a bare traceback (verify was hardened the same way
        # in spec 0009). Pattern mode writes the record before any unlink,
        # so a write fault here leaves the record intact, nothing deleted.
        raise fail(f"could not complete removal: {exc}") from exc
    typer.echo(_result_line(plan))
