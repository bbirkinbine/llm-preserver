"""``sources list [ARCHIVE]``: declared repos, sizes and pins, offline (spec 0031 4).

The human text appends ``sync failed: <at>`` to a source's dates when
its recorded sync failure is newer than its last success (spec 0034
criterion 3). It shows each pin with its submodule closure as stored:
the pin's direct links (``url @ sha``; each linked repo lists its own
pin, so the full closure is read by following them) and the links it
could not follow, with why.
"""

from llm_preserver.cli.app import ArchivePath
from llm_preserver.cli.sources_cmd.add import JsonOption
from llm_preserver.cli.sources_cmd.output import Outcome, run_command, sources_app
from llm_preserver.pull_preflight import human_size
from llm_preserver.sources.listing import ListResult, list_sources
from llm_preserver.sources.models import SourcePin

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
        dates = f"  added: {source.added_at}  last synced: {source.last_synced_at or 'never'}"
        if source.sync_failed_at is not None:
            dates += f"  sync failed: {source.sync_failed_at}"
        lines += [
            source.url,
            f"  path: {source.path}",
            dates,
            f"  size: {human_size(source.size_bytes)} ({source.size_bytes} bytes)",
            f"  pins: {len(source.pins)}",
        ]
        for stored in source.pins:
            lines += _pin_lines(SourcePin.model_validate(stored))
    for path in result.undeclared:
        lines.append(f"undeclared (not in sources.json, left in place): {path}")
    return lines


def _pin_lines(pin: SourcePin) -> list[str]:
    """One pin and its direct submodule links, followed and unresolved."""
    stamp = pin.model_dump(mode="json", include={"pinned_at"})["pinned_at"]
    lines = [f"    {pin.sha}  pinned {stamp}"]
    lines += [f"      submodule: {link.target} @ {link.pin}" for link in pin.submodules]
    for unresolved in pin.unresolved:
        url = unresolved.url or "(no url)"
        lines.append(
            f"      unresolved: {unresolved.path} -> {url} @ {unresolved.sha}: {unresolved.reason}"
        )
    return lines
