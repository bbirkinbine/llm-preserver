"""``admit`` scans the command, the note and every config first (spec 0036 criterion 9).

The scan is the one ``pair add`` uses (its rules live in
``test_pairings_secret_scan.py``; this module pins only the wiring). A
hit is an exit-2 problem whose ``input`` names the input (``--command``,
the command file, ``--note``, or the config) and whose text says
``line N``; nothing in the refusal carries the matched value. Nothing
is written: no version, no staging directory, no tool pin.

Expected red (test-first): ``admit`` does not scan yet (the admission
goes through: pytest's ``DID NOT RAISE``), and ``AdmitRequest`` has no
``configs`` field yet (a ``TypeError`` naming the missing keyword).
"""

import json
from dataclasses import dataclass
from pathlib import Path

import pytest
from git_shapes import refs_of
from pairing_shapes import Shelf
from produced_shapes import (
    admit_request,
    make_output,
    produced_shelf,
    refused,
    staged_dirs,
    version_path,
)
from secret_shapes import leaked, tokens
from sources_shapes import pin_ref, source_dir

TOKENS = tokens()


@dataclass
class Case:
    """One input carrying a secret: the request overrides and what to expect."""

    overrides: dict[str, object]
    value: str
    names: str
    line: int


@pytest.fixture
def arch(tmp_path: Path) -> Shelf:
    return produced_shelf(tmp_path)


def command_case(tmp_path: Path) -> Case:
    value = TOKENS["hf"]
    text = f'./llama-quantize \\\n  "$IN" "$OUT" \\\n  --hf-token {value} Q4_K_M'
    return Case({"command": text}, value, "--command", 3)


def command_file_case(tmp_path: Path) -> Case:
    value = TOKENS["openai-project"]
    path = make_output(tmp_path, "quantize.sh", b"", subdir="scripts")
    path.write_text(f"#!/bin/sh\nexport OPENAI_API_KEY={value}\n./run\n", encoding="utf-8")
    return Case({"command": None, "command_file": path}, value, "quantize.sh", 2)


def note_case(tmp_path: Path) -> Case:
    value = TOKENS["github-classic"]
    return Case({"note": f"quantized on the 24GB box\nGH_TOKEN={value}\n"}, value, "--note", 2)


def config_case(tmp_path: Path) -> Case:
    value = TOKENS["aws-access-key"]
    config = make_output(tmp_path, "merge.yaml", b"", subdir="cfg")
    config.write_text(
        f"merge_method: slerp\nbase_model: acme/tiny-chat\naws_key: {value}\n", encoding="utf-8"
    )
    return Case({"configs": [config]}, value, "merge.yaml", 3)


@pytest.mark.parametrize("build", [command_case, command_file_case, note_case, config_case])
def test_a_secret_in_any_input_refuses_the_admission_naming_input_and_line(
    arch: Shelf, tmp_path: Path, build: object
) -> None:
    case: Case = build(tmp_path)  # type: ignore[operator]

    error = refused(arch.root, admit_request(arch, make_output(tmp_path), **case.overrides))

    assert error.exit_code == 2  # type: ignore[attr-defined]
    (problem,) = error.problems  # type: ignore[attr-defined]
    assert problem.code == 2
    assert case.names in problem.input
    assert f"line {case.line}" in f"{problem.input} {problem.detail}"
    shown = f"{error} {error!r} " + json.dumps([p.to_dict() for p in error.problems])  # type: ignore[attr-defined]
    assert leaked(shown, case.value) == []
    assert not version_path(arch.root).exists()
    assert staged_dirs(arch.root) == []
    assert pin_ref(arch.engine_sha) not in refs_of(source_dir(arch.root, arch.engine))


def test_a_plan_run_refuses_a_secret_the_same_way(arch: Shelf, tmp_path: Path) -> None:
    case = note_case(tmp_path)

    error = refused(
        arch.root, admit_request(arch, make_output(tmp_path), **case.overrides), plan=True
    )

    (problem,) = error.problems  # type: ignore[attr-defined]
    assert (problem.code, error.exit_code) == (2, 2)  # type: ignore[attr-defined]
    assert "--note" in problem.input
