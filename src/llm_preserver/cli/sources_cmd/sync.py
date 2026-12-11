"""``sources sync [ARCHIVE] [--url URL]...``: refresh declared repos (spec 0031 2)."""

from typing import Annotated

import typer

from llm_preserver.cli.app import ArchivePath
from llm_preserver.cli.sources_cmd.add import JsonOption, PlanOption
from llm_preserver.cli.sources_cmd.output import (
    Outcome,
    current_policy,
    event_sink,
    run_command,
    sources_app,
)
from llm_preserver.sources.sync import SyncResult, sync_sources

SCHEMA = "llm-preserver.sources.sync/1"


@sources_app.command("sync")
def sync(
    path: ArchivePath,
    url: Annotated[
        list[str] | None,
        typer.Option("--url", help="Sync only this declared URL (repeatable)."),
    ] = None,
    plan: PlanOption = False,
    json_output: JsonOption = False,
) -> None:
    """Fetch every declared source repo (never pruning), or only --url ones."""

    def body() -> Outcome:
        result = sync_sources(
            path,
            policy=current_policy(),
            urls=url,
            plan=plan,
            on_event=event_sink(json_output),
        )
        return Outcome(
            message=_message(result),
            data=result.to_dict(),
            lines=_lines(result),
            exit_code=result.exit_code,
        )

    run_command(SCHEMA, json_output, body)


def _message(result: SyncResult) -> str:
    total = len(result.repos)
    if total == 0:
        return "no sources declared; nothing to sync"
    moved = sum(len(repo.moved) for repo in result.repos)
    failed = sum(1 for repo in result.repos if repo.error is not None)
    unstamped = sum(1 for r in result.repos if r.error is None and r.stamp_error is not None)
    unrecorded = sum(1 for r in result.repos if r.record_error is not None)
    if result.plan:
        summary = f"plan: {moved} ref(s) would move across {total} repo(s)"
    else:
        summary = f"synced {total - failed} of {total} repo(s); {moved} ref(s) moved"
    if failed:
        summary += f"; {failed} failed"
    if unstamped:
        summary += f"; {unstamped} sync time(s) not recorded"
    if unrecorded:
        summary += f"; {unrecorded} failure(s) not recorded"
    return summary


def _lines(result: SyncResult) -> list[str]:
    lines: list[str] = []
    for repo in result.repos:
        if repo.error is not None:
            lines.append(f"{repo.url}: {repo.error}")
            if repo.record_error is not None:
                lines.append(f"  the failure was not recorded: {repo.record_error}")
            continue
        lines.append(f"{repo.url}: {len(repo.moved)} ref(s) moved")
        for move in repo.moved:
            old = move.old if move.old is not None else "(new)"
            lines.append(f"  {move.ref}  {old} -> {move.new}")
        if repo.stamp_error is not None:
            lines.append(f"  fetched, but the sync time was not recorded: {repo.stamp_error}")
    return lines
