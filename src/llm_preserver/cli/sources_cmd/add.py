"""``sources add URL [ARCHIVE]``: declare a repo and fetch it (spec 0031 1)."""

from typing import Annotated

import typer

from llm_preserver.cli.app import ArchivePath
from llm_preserver.cli.sources_cmd.output import (
    Outcome,
    current_policy,
    event_sink,
    run_command,
    sources_app,
)
from llm_preserver.sources.add import AddResult, add_source

SCHEMA = "llm-preserver.sources.add/1"

PlanOption = Annotated[
    bool, typer.Option("--plan", help="Say what would happen; write and fetch nothing.")
]
JsonOption = Annotated[
    bool, typer.Option("--json", help="Write one JSON envelope to stdout (ADR 0005).")
]


@sources_app.command("add")
def add(
    url: Annotated[str, typer.Argument(help="Anonymous https://<host>/<owner>/<repo> URL.")],
    path: ArchivePath,
    plan: PlanOption = False,
    json_output: JsonOption = False,
) -> None:
    """Declare a source repo and fetch every branch and tag into the archive."""

    def body() -> Outcome:
        result = add_source(
            path, url, policy=current_policy(), plan=plan, on_event=event_sink(json_output)
        )
        return Outcome(message=_message(result), data=result.to_dict())

    run_command(SCHEMA, json_output, body)


def _message(result: AddResult) -> str:
    if result.plan:
        if result.changed:
            return f"plan: would add {result.url} and fetch it into {result.path}"
        return f"plan: {result.url} is already declared; nothing to do"
    if result.changed:
        return f"added {result.url}: every branch and tag fetched into {result.path}"
    return f"{result.url} is already declared; nothing changed ('sources sync' refreshes it)"
