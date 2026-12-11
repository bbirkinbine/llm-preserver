"""The migrate command: convert an archive to one directory per repo.

The escape hatch for ADR 0003. Preview-then-confirm like ``remove``
(spec 0010), because a bulk relocation of hundreds of gigabytes is not
something to discover after the fact — and, like remove, a
non-interactive run without ``--yes`` refuses rather than act on a
piped answer.

Nothing here re-downloads or re-hashes: paths *inside* an artifact are
unchanged, so recorded digests stay true and the manifests regenerate
from the record.
"""

import shlex
import sys
from pathlib import Path
from typing import Annotated

import typer

from llm_preserver.archive import LAYOUT_VERSION, ArchiveError, require_archive
from llm_preserver.archive_marker import read_marker
from llm_preserver.cli.app import ArchivePath, app, fail
from llm_preserver.cli.migrate_cmd.preview import echo_copy_scope, echo_plan
from llm_preserver.cli.migrate_cmd.progress import MigrateProgress
from llm_preserver.migrate import (
    MigrateError,
    MigrateEvents,
    MigrateUserError,
    copy_migration,
    execute_migration,
    plan_migration,
)
from llm_preserver.render import clean_text


def _stale_marker(path: Path) -> int | None:
    """The marker version when it is below the layout version, else None.

    An archive converted by hand, or by a run whose flip was skipped,
    keeps directories that need nothing yet a marker that says 1; the
    ``sources add`` hint would otherwise send it to a no-op forever
    (spec 0032 criterion 7).
    """
    version = read_marker(path)["schema_version"]
    return version if isinstance(version, int) and version < LAYOUT_VERSION else None


def _stuck_directories(path: Path) -> list[str]:
    """Directories ``layout_state`` still calls unmigrated.

    The marker flip refuses while any remain, and the plan cannot move
    them (for example a record whose ``hub_id`` disagrees with its
    directory), so promising a raise here would be a false claim.
    """
    from llm_preserver.layout import unmigrated_directories

    return unmigrated_directories(path)


def _rerun_command(path: Path, repos: list[str], dest: Path | None) -> str:
    """The exact command to resume with, quoted for paste (spec 0007)."""
    parts = ["llm-preserver", "migrate", str(path.resolve())]
    if dest is not None:
        parts.extend(["--to", str(dest.resolve())])
    for repo in repos:
        parts.extend(["--repo", repo])
    return " ".join(shlex.quote(clean_text(part, single_line=True)) for part in parts)


@app.command()
def migrate(
    path: ArchivePath,
    repo: Annotated[
        list[str] | None,
        typer.Option(
            "--repo",
            help="Convert only this <owner>/<repo> directory; repeatable.",
        ),
    ] = None,
    to: Annotated[
        Path | None,
        typer.Option(
            "--to",
            help="Write a converted copy at this root instead of migrating in place.",
        ),
    ] = None,
    view_dest: Annotated[
        list[str] | None,
        typer.Option(
            "--view-dest",
            help="A runtime-view destination to name in the refresh hint; repeatable. "
            "Never opened — migrate only prints the command to re-run.",
        ),
    ] = None,
    plan_only: Annotated[
        bool,
        typer.Option("--plan", help="Show what would move and change nothing."),
    ] = False,
    yes: Annotated[
        bool,
        typer.Option("--yes", help="Skip the confirmation prompt (scripted use)."),
    ] = False,
) -> None:
    """Convert an archive to one directory per source repo (ADR 0003)."""
    repos = list(repo or [])
    dests = [Path(dest) for dest in (view_dest or [])]
    try:
        require_archive(path)
        plan = plan_migration(path, repos or None)
    except MigrateUserError as exc:
        typer.echo(f"error [user input]: {clean_text(str(exc), single_line=True)}", err=True)
        raise typer.Exit(code=2) from exc
    except (ArchiveError, MigrateError) as exc:
        raise fail(str(exc)) from exc

    stale = _stale_marker(path) if plan.is_empty and to is None and not repos else None
    stuck = _stuck_directories(path) if stale is not None else []
    echo_plan(plan, path, dests)
    if stuck:
        names = ", ".join(clean_text(model_id, single_line=True) for model_id in stuck)
        message = (
            f"the archive marker stays at {stale}: {len(stuck)} directory(ies) still read as "
            f"unmigrated and migrate cannot move them: {names}; run 'verify' for the reason"
        )
        if plan_only:
            typer.echo(message)
            return
        raise fail(message)
    if stale is not None:
        verb = "would be" if plan_only else "will be"
        typer.echo(f"the archive marker {verb} raised from {stale} to {LAYOUT_VERSION}")
    if to is not None:
        echo_copy_scope(path, to, repos)
    if plan_only:
        return
    if plan.is_empty and to is None and stale is None:
        return
    if plan.is_empty and to is not None:
        # --to is a rehearsal and a backup, not only a conversion:
        # asking for a copy of an already-converted archive must
        # produce one rather than silently returning (review).
        typer.echo("nothing to convert; writing the requested copy")

    if not yes:
        if not sys.stdin.isatty():
            typer.echo(
                "error: refusing to migrate without a confirmation; "
                "pass --yes for non-interactive use",
                err=True,
            )
            raise typer.Exit(code=2)
        try:
            confirmed = typer.confirm("Migrate?")
        except typer.Abort:
            typer.echo("nothing migrated")
            return
        if not confirmed:
            typer.echo("nothing migrated")
            return

    progress = MigrateProgress()
    events = MigrateEvents(on_directory_start=progress.on_directory_start, on_file=progress.on_file)
    try:
        if to is not None:
            copy_migration(path, to, repos or None, events)
        else:
            execute_migration(path, plan, events)
    except KeyboardInterrupt:
        # There is no resume state to lose — the next plan re-derives
        # from disk — so the one thing worth printing is how to pick up
        # (spec 0007's contract).
        typer.echo("interrupted — migration incomplete", err=True)
        typer.echo(f"resume with: {_rerun_command(path, repos, to)}")
        raise typer.Exit(code=130) from None
    except MigrateUserError as exc:
        typer.echo(f"error [user input]: {clean_text(str(exc), single_line=True)}", err=True)
        raise typer.Exit(code=2) from exc
    except MigrateError as exc:
        raise fail(str(exc)) from exc

    if stale is not None:
        # The flip swallows a write failure (a read-only share), so
        # report what the marker says now, never what was intended.
        if _stale_marker(path) is not None:
            raise fail(
                f"could not raise the archive marker in {path} from {stale} to "
                f"{LAYOUT_VERSION}; check that archive.json is writable"
            )
        typer.echo(f"raised the archive marker from {stale} to {LAYOUT_VERSION}")
        return
    directories = len(plan.units)
    noun = "directory" if directories == 1 else "directories"
    where = f" into {to}" if to is not None else ""
    typer.echo(f"migrated {directories} {noun}{where}")
