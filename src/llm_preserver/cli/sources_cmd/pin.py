"""``sources pin URL SHA [ARCHIVE]``: hold a commit and its submodules (spec 0031 3)."""

from typing import Annotated

import typer

from llm_preserver.cli.app import ArchivePath, JsonOption
from llm_preserver.cli.sources_cmd.add import PlanOption
from llm_preserver.cli.sources_cmd.output import (
    Outcome,
    current_policy,
    event_sink,
    run_command,
    sources_app,
)
from llm_preserver.sources.pin import PinResult, pin_source

SCHEMA = "llm-preserver.sources.pin/1"


@sources_app.command("pin")
def pin(
    url: Annotated[str, typer.Argument(help="A declared source URL.")],
    sha: Annotated[str, typer.Argument(help="Full 40-hex commit SHA, already fetched.")],
    path: ArchivePath,
    plan: PlanOption = False,
    json_output: JsonOption = False,
) -> None:
    """Pin a commit so upstream rewrites cannot remove it, with its submodules."""

    def body() -> Outcome:
        result = pin_source(
            path, url, sha, policy=current_policy(), plan=plan, on_event=event_sink(json_output)
        )
        return Outcome(
            message=_message(result),
            data=result.to_dict(),
            lines=_lines(result),
            exit_code=result.exit_code,
        )

    run_command(SCHEMA, json_output, body)


def _message(result: PinResult) -> str:
    total = len(result.pinned)
    new = sum(1 for commit in result.pinned if commit.created)
    if result.plan:
        summary = f"plan: pinning {result.sha} in {result.url} would hold {total} commit(s), "
        summary += f"{new} not pinned yet"
    elif new:
        summary = f"pinned {result.sha} in {result.url}: {total} commit(s) held, {new} new"
    else:
        summary = f"{result.sha} in {result.url} is already pinned with its {total} commit(s)"
    if not result.complete:
        could = "would not be" if result.plan else "could not be"
        summary += (
            f"; closure incomplete: {len(result.unfetchable)} submodule commit(s) {could} fetched"
        )
    return summary


def _lines(result: PinResult) -> list[str]:
    lines = [
        f"  {'new' if commit.created else 'kept'}  {commit.url}  {commit.sha}"
        for commit in result.pinned
    ]
    for link in result.unfetchable:
        url = link.url or "(no URL in .gitmodules)"
        lines.append(f"  unfetchable  {link.path}  {url}  {link.sha}: {link.reason}")
    return lines
