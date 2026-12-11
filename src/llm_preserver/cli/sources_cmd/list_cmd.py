"""``sources list [ARCHIVE]``: declared repos, sizes and pins, offline (spec 0031 4)."""

from llm_preserver.cli.app import ArchivePath
from llm_preserver.cli.sources_cmd.add import JsonOption
from llm_preserver.cli.sources_cmd.output import Outcome, run_command, sources_app
from llm_preserver.pull_preflight import human_size
from llm_preserver.sources.listing import ListResult, list_sources

SCHEMA = "llm-preserver.sources.list/1"


@sources_app.command("list")
def list_command(path: ArchivePath, json_output: JsonOption = False) -> None:
    """List declared source repos; never contacts the network."""

    def body() -> Outcome:
        result = list_sources(path)
        return Outcome(message=_message(result), data=result.to_dict(), lines=_lines(result))

    run_command(SCHEMA, json_output, body)


def _message(result: ListResult) -> str:
    count = len(result.sources)
    summary = "no sources declared" if count == 0 else f"{count} source(s) declared"
    if result.undeclared:
        summary += f"; {len(result.undeclared)} undeclared repo director(ies) under sources/"
    return summary


def _lines(result: ListResult) -> list[str]:
    lines: list[str] = []
    for source in result.sources:
        synced = source.last_synced_at or "never"
        lines += [
            source.url,
            f"  path: {source.path}",
            f"  added: {source.added_at}  last synced: {synced}",
            f"  size: {human_size(source.size_bytes)} ({source.size_bytes} bytes)",
            f"  pins: {len(source.pins)}",
        ]
    for path in result.undeclared:
        lines.append(f"undeclared (not in sources.json, left in place): {path}")
    return lines
