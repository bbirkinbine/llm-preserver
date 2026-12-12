"""The pull command: argument surface over the shared pull core.

Fault-domain exceptions map to four distinct nonzero exit codes so a
human or an agent can triage a failure without reading source
(spec 0003); the mapping and the execution flow live in ``pull_exec``,
shared with the discover command (spec 0006).
"""

from typing import Annotated

import typer

from llm_preserver.archive import PRODUCED_PREFIX, ArchiveError, require_archive
from llm_preserver.cli.app import ArchivePath, app, fail
from llm_preserver.cli.pull_exec import (
    MAX_RATE_HELP,
    make_hub_client,
    resolve_max_rate_or_exit,
    run_pull,
    setup_logging,
)
from llm_preserver.layout import UnmigratedArchiveError, require_migrated_archive
from llm_preserver.render import clean_text


@app.command()
def pull(
    repo_id: Annotated[str, typer.Argument(help="Exact hub repo id (<namespace>/<repo>).")],
    # Path comes LAST: Click binds positionals left-to-right, so the
    # env-var fallback only works when the omittable argument trails.
    path: ArchivePath,
    include: Annotated[
        list[str] | None,
        typer.Option("--include", help="fnmatch pattern selecting files; repeatable."),
    ] = None,
    select_all: Annotated[
        bool,
        typer.Option(
            "--whole-repo",
            help="Full snapshot: download the named repo's whole tree (excludes --include).",
        ),
    ] = False,
    revision: Annotated[
        str | None,
        typer.Option(
            "--revision",
            help="Hugging Face branch, tag, or full commit SHA to pull from (default: the "
            "repo's default branch). llm-preserver resolves it to an immutable commit before "
            "downloading, and records only that commit.",
        ),
    ] = None,
    model: Annotated[
        str | None,
        typer.Option("--model", hidden=True),
    ] = None,
    role: Annotated[
        list[str] | None,
        typer.Option("--role", help="Role to assign the model at pull time; repeatable."),
    ] = None,
    base_model: Annotated[
        str | None,
        typer.Option(
            "--base-model",
            help="Record <owner>/<repo> as this model's lineage. Affects the record only, "
            "never where the files land.",
        ),
    ] = None,
    refresh_docs: Annotated[
        bool,
        typer.Option(
            "--refresh-docs",
            help="Replace changed upstream documentation files (never weights); "
            "the archived copies are kept under a dated name.",
        ),
    ] = False,
    replace: Annotated[
        list[str] | None,
        typer.Option(
            "--replace",
            help="Replace a changed non-weight file matching this hub-path pattern "
            "(repeatable); the archived copy is kept under a dated name.",
        ),
    ] = None,
    plan: Annotated[
        bool,
        typer.Option(
            "--plan",
            help="Dry run: print what the pull would do, then exit without downloading or writing.",
        ),
    ] = False,
    yes: Annotated[
        bool,
        typer.Option(
            "--yes",
            help="Auto-accept the size confirmation (never the grouping confirm).",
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
                "Print a plain-text progress line every 30 s and a closing summary "
                "(for agent-driven and non-TTY runs; the client draws no bar of its own)."
            ),
        ),
    ] = False,
    max_rate: Annotated[
        str | None,
        typer.Option("--max-rate", metavar="RATE", help=MAX_RATE_HELP),
    ] = None,
) -> None:
    """Pull selected files (or with --whole-repo, the whole tree) from a Hugging Face repo."""
    setup_logging(verbose, hf_logging=hf_logging)
    if model is not None:
        # ADR 0003: the destination is a pure function of the typed repo
        # id, so there is no directory left to choose. Kept as a hidden
        # option rather than deleted outright — click's bare "no such
        # option" would not say what to do instead.
        typer.echo(
            "error [user input]: --model is gone; a pull now lands in the directory named by "
            "the repo id you type. Pull the repo id you want archived "
            f"(for {model}, run: pull {model})",
            err=True,
        )
        raise typer.Exit(code=2)
    if repo_id.startswith(PRODUCED_PREFIX):
        # Spec 0036 criterion 19: an @ id names a produced artifact, which
        # never came from a hub; refused before any client is built.
        typer.echo(
            f"error [user input]: {clean_text(repo_id, single_line=True)} is a produced "
            "artifact id (@NAMESPACE/NAME), not a hub repo; produced artifacts enter the "
            "archive with 'admit', never 'pull'",
            err=True,
        )
        raise typer.Exit(code=2)
    if select_all and include:
        # Mutually exclusive shapes (spec 0004); refuse before any
        # network call or client construction.
        typer.echo(
            "error [user input]: --whole-repo and --include are mutually exclusive; "
            "pass --whole-repo for the whole tree or --include patterns for a selection",
            err=True,
        )
        raise typer.Exit(code=2)
    if revision is not None and revision.strip() in ("", ".", ".."):
        # Spec 0024: an empty selector would silently mean "default
        # branch" to some layers and an error to others, and a bare "."
        # or ".." is a URL dot segment — the HTTP client normalizes
        # `/revision/..` away, which would quietly read the default
        # branch (security review, 2026-10-20). Git forbids both as ref
        # names, so refusing them rejects nothing real. Refused before
        # any network call or client construction.
        typer.echo(
            "error [user input]: --revision must name a branch, tag, or full commit SHA "
            f"(got {clean_text(repr(revision), single_line=True)}); "
            "omit --revision to pull the repo's default branch",
            err=True,
        )
        raise typer.Exit(code=2)
    # Spec 0028: a bad cap from either source is exit 2, refused before
    # any archive check or client build, exactly like --revision above.
    rate_cap = resolve_max_rate_or_exit(max_rate)
    # Fail fast on a bad archive path — before any network call or prompt.
    # The content gate rides here too: an unconverted archive must not
    # take new content (spec 0017 criteria 23-25), and refusing before
    # the hub client is even built keeps it off the network.
    try:
        require_archive(path)
        require_migrated_archive(path)
    except ArchiveError as exc:
        raise fail(str(exc)) from exc
    except UnmigratedArchiveError as exc:
        typer.echo(f"error [user input]: {clean_text(str(exc), single_line=True)}", err=True)
        raise typer.Exit(code=2) from exc
    run_pull(
        path,
        repo_id,
        make_hub_client(None if rate_cap is None else rate_cap[0]),
        include=list(include or []),
        select_all=select_all,
        roles=tuple(role or ()),
        base_model=base_model,
        refresh_docs=refresh_docs,
        replace=list(replace or []),
        plan=plan,
        yes=yes,
        hf_logging=hf_logging,
        progress=progress,
        revision=revision,
        rate_cap=rate_cap,
    )
