"""``admit`` progress: one event per output copy and per output hash (spec 0036 plan, risks).

Large outputs are read twice (copy, then hash of the staged copy), so
each step reports once per output on the ``on_event`` sink, the sink
``sources pin`` already uses for its fetch events; the CLI renders them
on stderr, as JSON lines under ``--json`` (the ``sources`` and ``pair``
convention). The event names are the implementation's choice: these
tests pin that each output is named by exactly two distinct events (a
copy and a hash), the same two for every output. An event names an
output when one of its string fields is the output's path inside the
version, or ends with it.

Expected red (review round 1 fixes): ``admit`` emits no per-output
events (behavior-level ``AssertionError``).
"""

import json
from pathlib import Path

import click
import pytest
from pairing_shapes import Shelf
from produced_shapes import OUTPUT_REL, admit_cli, admit_request, make_output, produced_shelf
from sources_shapes import file_policy

SECOND_REL = "gguf/tiny-chat-mine-Q5_K_M.gguf"


@pytest.fixture
def arch(tmp_path: Path) -> Shelf:
    return produced_shelf(tmp_path)


def naming(events: list[tuple[str, dict[str, object]]], rel: str) -> list[str]:
    """The names of the events that name output ``rel``, in order."""
    return [
        name
        for name, fields in events
        if any(isinstance(v, str) and (v == rel or v.endswith(f"/{rel}")) for v in fields.values())
    ]


def assert_one_copy_and_one_hash_event_each(
    events: list[tuple[str, dict[str, object]]], rels: list[str]
) -> None:
    per_output = {rel: naming(events, rel) for rel in rels}
    for rel, names in per_output.items():
        assert len(names) == 2 and len(set(names)) == 2, (rel, events)
    assert len({frozenset(names) for names in per_output.values()}) == 1, per_output


def test_each_output_gets_one_copy_event_and_one_hash_event(arch: Shelf, tmp_path: Path) -> None:
    from llm_preserver.produced.admit import admit

    first = make_output(tmp_path, "a.gguf", b"first output bytes", subdir="a")
    second = make_output(tmp_path, "b.gguf", b"second output bytes", subdir="b")
    request = admit_request(
        arch, first, outputs=[f"{first}:{OUTPUT_REL}", f"{second}:{SECOND_REL}"]
    )
    events: list[tuple[str, dict[str, object]]] = []

    admit(
        arch.root,
        request,  # type: ignore[arg-type]
        policy=file_policy(),
        on_event=lambda name, fields: events.append((name, fields)),
    )

    assert_one_copy_and_one_hash_event_each(events, [OUTPUT_REL, SECOND_REL])


def test_admit_json_writes_the_output_events_as_json_lines_on_stderr(
    arch: Shelf, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = make_output(tmp_path, "a.gguf", b"first output bytes", subdir="a")
    second = make_output(tmp_path, "b.gguf", b"second output bytes", subdir="b")

    result = admit_cli(monkeypatch, arch, first, "--output", f"{second}:{SECOND_REL}", "--json")

    assert result.exit_code == 0, click.unstyle(result.output)  # type: ignore[attr-defined]
    lines = [json.loads(line) for line in result.stderr.splitlines() if line.startswith("{")]  # type: ignore[attr-defined]
    events = [(str(line.pop("event")), line) for line in lines if "event" in line]
    assert_one_copy_and_one_hash_event_each(events, [OUTPUT_REL, SECOND_REL])
