"""CLI wiring for ``pair add`` and ``pair list`` (spec 0033 criteria 1, 4, 6, 6a, 11).

The rules are pinned at the library level (``test_pairings_*.py``);
these tests check only the wiring. ``pair add MODEL_ID --engine URL
--commit SHA --file PATH:ROLE ... [--depends URL@SHA ...] [--launch
TEXT | --launch-file FILE] [--note TEXT] [ARCHIVE] [--json] [--plan]``
writes one ADR 0005 envelope (schema ``llm-preserver.pair.add/1``;
``data`` is ``PairResult.to_dict()``: at least ``id``, ``model_id``,
``path``, ``already_recorded``, ``plan``, ``complete``; a refusal's
``data.problems`` lists ``{code, input, detail}``). ``pair list
[MODEL_ID] [ARCHIVE]`` (schema ``llm-preserver.pair.list/1``; ``data.
pairings`` holds ``{path, state, pairing}`` with ``pairing.json``
inlined). Exit codes match with and without ``--json``.

The ``file://`` seam is ``llm_preserver.cli.sources_cmd.URL_POLICY``
(the one the ``sources`` tests patch), read at call time. Output is
``click.unstyle``d before substring asserts.

Spec 0034 criterion 5: ``pair list`` text prints ``  note: <note>``
right after the ``launch:`` line when the pairing has a note, on one
line as the launch line is.

Expected red (test-first): no ``pair`` command group yet (Click usage
error, exit 2; a behavior-level AssertionError on the exit code).
"""

import json
from collections.abc import Callable
from pathlib import Path

import click
import pytest
from migrate_shapes import Q4_REL
from pairing_shapes import (
    COMPANION_ID,
    COMPANION_REL,
    LAUNCH,
    MODEL_ID,
    Shelf,
    corrupt_sources_json,
    model_pairings,
    pair,
    partial_engine,
    read_pairing,
    request,
    shelf,
)
from produced_shapes import OUTPUT_REL, PRODUCED_ID, admit, admit_request, make_output
from secret_shapes import leaked, tokens
from sources_shapes import file_policy
from typer.testing import CliRunner, Result

from llm_preserver.cli import app

runner = CliRunner()


@pytest.fixture
def cli(monkeypatch: pytest.MonkeyPatch) -> Callable[..., Result]:
    """``llm-preserver pair <argv>`` under the test ``file://`` policy."""
    monkeypatch.delenv("LLM_PRESERVER_ARCHIVE", raising=False)

    def invoke(*argv: str, env: dict[str, str] | None = None) -> Result:
        monkeypatch.setattr("llm_preserver.cli.sources_cmd.URL_POLICY", file_policy())
        return runner.invoke(app, ["pair", *argv], env=env)

    return invoke


@pytest.fixture
def arch(tmp_path: Path) -> Shelf:
    return shelf(tmp_path)


def envelope(result: Result) -> dict:
    loaded: dict = json.loads(result.stdout)
    return loaded


def add_argv(arch: Shelf, *extra: str, model: str = MODEL_ID, rel: str = Q4_REL) -> list[str]:
    return [
        "add",
        model,
        "--engine",
        arch.engine.url,
        "--commit",
        arch.engine_sha,
        "--file",
        f"{rel}:primary",
        "--depends",
        f"{arch.dep.url}@{arch.dep_sha}",
        *extra,
        str(arch.root),
    ]


def test_pair_add_json_is_one_envelope_and_a_re_run_says_already_recorded(
    cli: Callable[..., Result], arch: Shelf
) -> None:
    first = cli(*add_argv(arch, "--launch", LAUNCH, "--note", "2x 24GB GPUs", "--json"))
    again_text = cli(*add_argv(arch, "--launch", LAUNCH, "--note", "2x 24GB GPUs"))
    again_json = cli(*add_argv(arch, "--launch", LAUNCH, "--note", "2x 24GB GPUs", "--json"))

    assert first.exit_code == again_text.exit_code == again_json.exit_code == 0, first.output
    doc = envelope(first)
    assert doc["schema"] == "llm-preserver.pair.add/1"
    assert (doc["ok"], doc["exit_code"], doc["fault_domain"]) == (True, 0, "success")
    data = doc["data"]
    assert set(data) >= {"id", "model_id", "path", "already_recorded", "plan", "complete"}
    (directory,) = model_pairings(arch.root)
    assert (data["id"], data["model_id"], data["already_recorded"]) == (
        directory.name,
        MODEL_ID,
        False,
    )
    stored = read_pairing(directory)
    assert (stored["launch"], stored["note"]) == (LAUNCH, "2x 24GB GPUs")
    assert [d["pin"] for d in stored["depends"]] == [arch.dep_sha]
    for line in first.stderr.splitlines():
        if line.strip():
            assert isinstance(json.loads(line), dict)
    assert envelope(again_json)["data"]["already_recorded"] is True
    assert envelope(again_json)["data"]["id"] == directory.name
    assert envelope(again_json)["message"] in click.unstyle(again_text.output)


def test_pair_add_reads_the_launch_file(
    cli: Callable[..., Result], arch: Shelf, tmp_path: Path
) -> None:
    launch_file = tmp_path / "launch.sh"
    launch_file.write_text('./llama-server -m "$MODEL"\n', encoding="utf-8")

    from_file = cli(*add_argv(arch, "--launch-file", str(launch_file)))
    assert from_file.exit_code == 0, from_file.output
    (directory,) = model_pairings(arch.root)
    assert read_pairing(directory)["launch"] == './llama-server -m "$MODEL"'


def test_pair_add_refusal_exits_the_same_either_way_and_lists_problems(
    cli: Callable[..., Result], arch: Shelf
) -> None:
    (arch.root / "models" / MODEL_ID / Q4_REL).write_bytes(b"truncated")

    as_json = cli(*add_argv(arch, "--json"))
    as_text = cli(*add_argv(arch))

    assert as_json.exit_code == as_text.exit_code == 5, as_json.output
    doc = envelope(as_json)
    assert (doc["ok"], doc["exit_code"], doc["fault_domain"]) == (False, 5, "integrity")
    (problem,) = doc["data"]["problems"]
    assert set(problem) >= {"code", "input", "detail"}
    assert problem["code"] == 5
    assert Q4_REL in problem["input"]
    assert Q4_REL in click.unstyle(as_text.output)
    assert model_pairings(arch.root) == []


def test_pair_add_plan_writes_nothing(cli: Callable[..., Result], arch: Shelf) -> None:
    result = cli(*add_argv(arch, "--plan", "--json"))

    assert result.exit_code == 0, result.output
    assert envelope(result)["data"]["plan"] is True
    assert not (arch.root / "pairings").exists()


def test_pair_add_refuses_a_file_of_a_produced_version_at_exit_two(
    cli: Callable[..., Result], arch: Shelf, tmp_path: Path
) -> None:
    # Spec 0036 non-goal: pairings on produced artifacts are spec 0037's.
    admit(arch.root, admit_request(arch, make_output(tmp_path)))
    produced_file = f"{PRODUCED_ID}/v1/{OUTPUT_REL}"

    result = cli(*add_argv(arch, "--file", f"{produced_file}:draft", "--json"))

    assert result.exit_code == 2, click.unstyle(result.output)
    assert any(produced_file in p["input"] for p in envelope(result)["data"]["problems"])
    assert model_pairings(arch.root) == []


def test_pair_list_shows_every_pairing_and_filters_by_model(
    cli: Callable[..., Result], arch: Shelf
) -> None:
    assert cli(*add_argv(arch, "--launch", LAUNCH)).exit_code == 0
    assert cli(*add_argv(arch, model=COMPANION_ID, rel=COMPANION_REL)).exit_code == 0
    (own,) = model_pairings(arch.root)
    (companion,) = model_pairings(arch.root, COMPANION_ID)

    scoped = cli("list", MODEL_ID, str(arch.root), "--json")
    everything = cli("list", env={"LLM_PRESERVER_ARCHIVE": str(arch.root)})

    assert scoped.exit_code == everything.exit_code == 0, scoped.output
    doc = envelope(scoped)
    assert doc["schema"] == "llm-preserver.pair.list/1"
    (entry,) = doc["data"]["pairings"]
    assert entry["state"] == "recorded"
    assert entry["pairing"] == read_pairing(own)
    text = click.unstyle(everything.output)
    for model_id, directory in ((MODEL_ID, own), (COMPANION_ID, companion)):
        assert model_id in text
        assert directory.name in text
    for shown in (
        arch.engine.url,
        arch.engine_sha,
        Q4_REL,
        COMPANION_REL,
        arch.dep.url,
        "recorded",
    ):
        assert shown in text, f"{shown} missing from pair list output"


def test_pair_add_refuses_a_secret_in_the_launch_line_without_echoing_it(
    cli: Callable[..., Result], arch: Shelf
) -> None:
    value = tokens()["hf"]
    launch = f"HF_TOKEN={value} ./llama-server -m model.gguf"

    as_json = cli(*add_argv(arch, "--launch", launch, "--json"))
    as_text = cli(*add_argv(arch, "--launch", launch))

    assert as_json.exit_code == as_text.exit_code == 2, as_json.output
    doc = envelope(as_json)
    assert (doc["ok"], doc["exit_code"], doc["fault_domain"]) == (False, 2, "user-input")
    (problem,) = doc["data"]["problems"]
    assert "--launch" in problem["input"]
    assert "line 1" in f"{problem['input']} {problem['detail']}"
    assert "--launch" in click.unstyle(as_text.output)
    for result in (as_json, as_text):
        assert leaked(result.output + result.stderr, value) == []
    assert not (arch.root / "pairings").exists()


def test_pair_list_json_gives_each_pairing_its_closure_state(
    cli: Callable[..., Result], arch: Shelf, tmp_path: Path
) -> None:
    whole = pair(arch.root, request(arch))
    url, sha = partial_engine(tmp_path, arch.root)
    partial = pair(arch.root, request(arch, engine=url, commit=sha))

    listed = envelope(cli("list", MODEL_ID, str(arch.root), "--json"))
    corrupt_sources_json(arch.root)
    unknown = cli("list", MODEL_ID, str(arch.root), "--json")

    states = {e["id"]: e["closure_incomplete"] for e in listed["data"]["pairings"]}
    assert states == {whole.id: False, partial.id: True}  # type: ignore[attr-defined]
    assert unknown.exit_code == 0, unknown.output
    assert {e["closure_incomplete"] for e in envelope(unknown)["data"]["pairings"]} == {None}


def test_pair_list_marks_an_incomplete_closure_on_the_pairings_head_line(
    cli: Callable[..., Result], arch: Shelf, tmp_path: Path
) -> None:
    whole = pair(arch.root, request(arch))
    url, sha = partial_engine(tmp_path, arch.root)
    partial = pair(arch.root, request(arch, engine=url, commit=sha))

    text = click.unstyle(cli("list", MODEL_ID, str(arch.root)).output)

    heads = {line.split()[1]: line for line in text.splitlines() if line.startswith(MODEL_ID)}
    assert heads[partial.id].endswith("closure incomplete"), text  # type: ignore[attr-defined]
    assert "closure" not in heads[whole.id], text  # type: ignore[attr-defined]


def block_of(text: str, pairing_id: str) -> list[str]:
    """``pair list`` lines from ``pairing_id``'s head line to the next head line."""
    lines = text.splitlines()
    start = next(i for i, line in enumerate(lines) if line.split()[1:2] == [pairing_id])
    rest = lines[start + 1 :]
    end = next((i for i, line in enumerate(rest) if not line.startswith("  ")), len(rest))
    return lines[start : start + 1 + end]


def test_pair_list_prints_the_note_on_one_line_right_after_the_launch_line(
    cli: Callable[..., Result], arch: Shelf
) -> None:
    noted = pair(arch.root, request(arch, note="2x 24GB GPUs\ndriver 5xx"))
    plain = pair(arch.root, request(arch, launch=LAUNCH + " --flash-attn"))

    result = cli("list", MODEL_ID, str(arch.root))

    assert result.exit_code == 0, result.output
    text = click.unstyle(result.output)
    with_note = block_of(text, noted.id)  # type: ignore[attr-defined]
    launch_at = with_note.index(f"  launch: {LAUNCH}")
    assert with_note[launch_at + 1 : launch_at + 2] == ["  note: 2x 24GB GPUs driver 5xx"], (
        with_note
    )
    assert not any("note:" in line for line in block_of(text, plain.id)), text  # type: ignore[attr-defined]
