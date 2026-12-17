"""The ``discover`` Typer command: argument surface for the interactive flow.

Drives the spec 0006 flow in ``flow``. Spec 0040 removed the second,
store-matching mode and its flags.
"""

from pathlib import Path
from typing import Annotated

import typer

from llm_preserver.archive import ArchiveError, require_archive
from llm_preserver.cli.app import app, fail
from llm_preserver.cli.discover_cmd.flow import run_discovery
from llm_preserver.cli.pull_exec import (
    MAX_RATE_HELP,
    exit_for_pull_error,
    make_hub_client,
    resolve_max_rate_or_exit,
    setup_logging,
)
from llm_preserver.hub import PullError
from llm_preserver.render import clean_text


def refuse(message: str) -> typer.Exit:
    """Print a user-input refusal to stderr and return an exit-2."""
    typer.echo(f"error: {clean_text(message, single_line=True)}", err=True)
    return typer.Exit(code=2)


@app.command()
def discover(
    # Both positionals are optional at the Typer level and re-required
    # below: ``path`` so it can come from the environment, ``query`` so
    # a missing one gets this command's own exit-2 message.
    query: Annotated[
        str | None, typer.Argument(help="Free-text hub search (the hub's own results).")
    ] = None,
    # Path comes LAST: Click binds positionals left-to-right, so the
    # env-var fallback only works when the omittable argument trails.
    path: Annotated[
        Path | None,
        typer.Argument(
            envvar="LLM_PRESERVER_ARCHIVE",
            help="Archive root directory (falls back to $LLM_PRESERVER_ARCHIVE).",
        ),
    ] = None,
    plan: Annotated[
        bool,
        typer.Option(
            "--plan",
            help="Dry run the final pull: print what it would do, write nothing.",
        ),
    ] = False,
    verbose: Annotated[
        bool, typer.Option("--verbose", help="Show per-file progress and client detail.")
    ] = False,
    hf_logging: Annotated[
        bool,
        typer.Option(
            "--hf-logging",
            help="Show the HF client's own transfer telemetry (stalls, retries, backoff).",
        ),
    ] = False,
    progress: Annotated[
        bool,
        typer.Option(
            "--progress",
            help=(
                "Pass --progress to the pull: a plain-text progress line every 30 s "
                "and a closing summary."
            ),
        ),
    ] = False,
    max_rate: Annotated[
        str | None,
        typer.Option("--max-rate", metavar="RATE", help=f"Pass to the pull. {MAX_RATE_HELP}"),
    ] = None,
) -> None:
    """Find a model by name and pull it — search, model tree, pull, no browser."""
    setup_logging(verbose, hf_logging=hf_logging)
    if query is None:
        raise refuse("missing QUERY argument — what should the hub search for?")
    if path is None:
        raise refuse("missing archive PATH argument (or set $LLM_PRESERVER_ARCHIVE)")
    # Spec 0028: refused at exit 2 before the archive check, as in pull.
    rate_cap = resolve_max_rate_or_exit(max_rate)
    # Fail fast on a bad archive path — before any network call.
    try:
        require_archive(path)
    except ArchiveError as exc:
        raise fail(str(exc)) from exc
    client = make_hub_client(None if rate_cap is None else rate_cap[0])
    try:
        run_discovery(
            path,
            client,
            query,
            plan,
            hf_logging=hf_logging,
            progress=progress,
            rate_cap=rate_cap,
        )
    except PullError as exc:
        raise exit_for_pull_error(exc) from exc
