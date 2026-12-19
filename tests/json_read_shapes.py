"""Running ``status``, ``show`` and ``verify`` with ``--json`` (spec 0041 criterion 12).

Plain helpers, no fixtures, like ``produced_shapes.py``. :func:`run_json`
makes the checks that hold for every form of the three commands, so each
test asserts only its own facts:

* the same command without ``--json`` exits with the expected code, which
  shows the archive is built right before anything new is judged;
* stdout is one JSON document on one line and nothing else;
* the envelope has the ADR 0005 keys and agrees with the exit code;
* every stderr line is a JSON object naming its ``event``.

The key sets are the spec's ``### JSON fields`` section. They are compared
exactly: an extra or renamed key changes a published document.

The ``--json`` run comes first, because a full ``verify`` rewrites the
manifests and the text run would otherwise hide what it changed.

Expected red (test-first): the three commands refuse ``--json`` as an
unknown option (exit 2).
"""

import json
from pathlib import Path

import click
from typer.testing import CliRunner, Result

from llm_preserver.cli import app

ENVELOPE_KEYS = ["schema", "ok", "exit_code", "fault_domain", "message", "data", "next"]
"""ADR 0005 rule 3, in its order."""

FAULT_DOMAINS = {
    0: "success",
    1: "archive-usage",
    2: "user-input",
    3: "local-environment",
    5: "integrity",
    130: "interrupted",
}
"""``docs/cli.md``'s exit-code table, for the codes these commands use."""

SHARD_SET_KEYS = {
    "name",
    "state",
    "source",
    "required",
    "archived",
    "missing",
    "names_disagree",
    "note",
    "named_by",
}
SCOPE_KEYS = {"format", "quantization", "source_repo", "scope", "revision"}

EVENT_KEYS = {
    "model-start": {"event", "model_id", "file_count", "recorded_bytes"},
    "file-start": {"event", "path", "size_bytes"},
    "manifest-not-refreshed": {"event", "model_id", "error"},
    "note": {"event", "message"},
}


def invoke(*argv: str) -> Result:
    """One CLI run."""
    return CliRunner().invoke(app, list(argv))


def _ended_cleanly(result: Result) -> bool:
    return result.exception is None or isinstance(result.exception, SystemExit)


def run_json(*argv: str, code: int = 0) -> tuple[dict, list[dict]]:
    """Run ``argv`` with and without ``--json``; return the envelope and the stderr events.

    Args:
        argv: The command and its arguments, without ``--json``.
        code: The exit code both runs must give.
    """
    as_json = invoke(*argv, "--json")
    as_text = invoke(*argv)
    said = click.unstyle(as_text.output)
    assert _ended_cleanly(as_text), repr(as_text.exception)
    assert as_text.exit_code == code, f"fixture: the text run says otherwise\n{said}"

    refused = click.unstyle(as_json.stderr)
    assert "No such option: --json" not in refused, f"{argv[0]} has no --json yet"
    assert _ended_cleanly(as_json), repr(as_json.exception)
    assert as_json.exit_code == code, as_json.output

    assert as_json.stdout.count("\n") == 1, as_json.stdout
    assert as_json.stdout.endswith("\n")
    assert "\x1b" not in as_json.stdout
    envelope = json.loads(as_json.stdout)
    assert list(envelope) == ENVELOPE_KEYS
    assert envelope["schema"] == f"llm-preserver.{argv[0]}/1"
    assert envelope["ok"] is (code == 0)
    assert envelope["exit_code"] == code
    assert envelope["fault_domain"] == FAULT_DOMAINS[code]
    assert envelope["message"].strip()
    assert "\n" not in envelope["message"]
    for step in envelope["next"]:
        assert set(step) == {"argv", "shell", "why"}

    events = [json.loads(line) for line in as_json.stderr.splitlines() if line.strip()]
    for event in events:
        assert set(event) == EVENT_KEYS[event["event"]], event
    return envelope, events


def read_json(*argv: str, code: int = 0) -> dict:
    """The envelope alone (see :func:`run_json`)."""
    return run_json(*argv, code=code)[0]


def refused(*argv: str, code: int = 1) -> dict:
    """The envelope of a stop: ``data`` is ``{}`` and ``message`` is what the human reads."""
    envelope, events = run_json(*argv, code=code)
    assert envelope["data"] == {}
    assert events == []
    assert envelope["message"] in click.unstyle(invoke(*argv).stderr)
    return envelope


def next_argvs(envelope: dict) -> list[list[str]]:
    """The envelope's follow-up commands."""
    return [step["argv"] for step in envelope["next"]]


def events_named(events: list[dict], name: str) -> list[dict]:
    """The events called ``name``, in order."""
    return [event for event in events if event["event"] == name]


def listed_pairings(root: Path) -> dict[str, dict]:
    """``pair list --json``'s entries for the whole archive, by ``<filed-under>/<id>``."""
    result = CliRunner().invoke(
        app, ["pair", "list", "--json"], env={"LLM_PRESERVER_ARCHIVE": str(root)}
    )
    assert result.exit_code == 0, result.output
    entries = json.loads(result.stdout)["data"]["pairings"]
    return {f"{entry['model_id']}/{entry['id']}": entry for entry in entries}


def by_id(entries: list[dict]) -> dict[str, dict]:
    """Pairing objects by ``<filed-under>/<id>``, refusing a duplicate."""
    found = {f"{entry['model_id']}/{entry['id']}": entry for entry in entries}
    assert len(found) == len(entries), entries
    return found


def as_listed(entries: list[dict]) -> dict[str, dict]:
    """``show``'s pairings by id, without the one field ``pair list`` does not give (spec 0042)."""
    return by_id(
        [
            {key: value for key, value in entry.items() if key != "partly_paired_sets"}
            for entry in entries
        ]
    )


def make_unwalkable(directory: Path) -> None:
    """Put a symlink where ``directory`` was (or would be): every reader refuses to walk it.

    Works as root and on every platform, unlike a mode-0 directory.
    """
    aside = directory.with_name(f"{directory.name}-aside")
    if directory.exists():
        directory.rename(aside)
    else:
        aside.mkdir()
    directory.symlink_to(aside, target_is_directory=True)


def drop_pins(root: Path, url: str) -> None:
    """Remove every pin record of ``url`` from ``sources.json``; the refs stay."""
    path = root / "sources" / "sources.json"
    loaded = json.loads(path.read_text(encoding="utf-8"))
    (entry,) = [entry for entry in loaded["sources"] if entry["url"] == url]
    assert entry["pins"]
    entry["pins"] = []
    path.write_text(json.dumps(loaded, indent=2) + "\n", encoding="utf-8")


def plant_unreadable_pairing(root: Path, model_id: str) -> str:
    """File a ``pairing.json`` that is not JSON under ``model_id``; return its directory name."""
    directory = root / "pairings" / model_id / "2099-01-01-llama.cpp"
    directory.mkdir(parents=True)
    (directory / "pairing.json").write_text("{not json", encoding="utf-8")
    return directory.name
