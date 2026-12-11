"""``add_pairing`` scans the launch line and note first (spec 0033 criteria 5, 6).

The launch line (``--launch`` or ``--launch-file``) and the note are
scanned before anything is written. A hit is an exit-2 ``Problem``
whose ``input`` names the input (``--launch``, ``--note``, or the launch
file's path as given) and whose text (input or detail) says ``line N``;
nothing in the refusal carries the matched value. Nothing is written:
no pairing directory, and no pin ref, since pinning is a write too. The
scan's rules live in ``test_pairings_secret_scan.py``; this module pins
only the wiring.
"""

import json
from dataclasses import dataclass
from pathlib import Path

import pytest
from git_shapes import refs_of
from pairing_shapes import Shelf, refused, request, shelf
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
    return shelf(tmp_path)


def launch_case(arch: Shelf, tmp_path: Path) -> Case:
    value = TOKENS["hf"]
    text = f"./llama-server \\\n  -m $MODEL \\\n  --hf-token {value}"
    return Case({"launch": text}, value, "--launch", 3)


def launch_file_case(arch: Shelf, tmp_path: Path) -> Case:
    value = TOKENS["openai-project"]
    path = tmp_path / "launch.sh"
    path.write_text(f"#!/bin/sh\nexport OPENAI_API_KEY={value}\n./run\n", encoding="utf-8")
    return Case({"launch": None, "launch_file": path}, value, "launch", 2)


def note_case(arch: Shelf, tmp_path: Path) -> Case:
    value = TOKENS["github-classic"]
    return Case({"note": f"2x 24GB GPUs\nGH_TOKEN={value}\n"}, value, "--note", 2)


@pytest.mark.parametrize("build", [launch_case, launch_file_case, note_case])
def test_a_secret_in_any_input_refuses_the_pairing_naming_input_and_line(
    arch: Shelf, tmp_path: Path, build: object
) -> None:
    case: Case = build(arch, tmp_path)  # type: ignore[operator]

    error = refused(arch.root, request(arch, **case.overrides))

    assert error.exit_code == 2  # type: ignore[attr-defined]
    (problem,) = error.problems  # type: ignore[attr-defined]
    assert problem.code == 2
    assert case.names in problem.input
    assert f"line {case.line}" in f"{problem.input} {problem.detail}"
    shown = f"{error} {error!r} " + json.dumps([p.to_dict() for p in error.problems])  # type: ignore[attr-defined]
    assert leaked(shown, case.value) == []
    assert not (arch.root / "pairings").exists()
    assert pin_ref(arch.engine_sha) not in refs_of(source_dir(arch.root, arch.engine))


def test_a_plan_run_refuses_a_secret_the_same_way(arch: Shelf) -> None:
    value = TOKENS["github-fine-grained"]

    error = refused(arch.root, request(arch, note=f"token {value}"), plan=True)

    assert error.exit_code == 2  # type: ignore[attr-defined]
    assert ["--note" in p.input for p in error.problems] == [True]  # type: ignore[attr-defined]
    assert leaked(str(error), value) == []


def test_launch_and_launch_file_together_report_both_flags_and_the_launch_secret(
    arch: Shelf, tmp_path: Path
) -> None:
    value = TOKENS["hf"]
    launch_file = tmp_path / "launch.sh"
    launch_file.write_text("./llama-server -m $MODEL\n", encoding="utf-8")

    error = refused(
        arch.root,
        request(arch, launch=f"./llama-server --hf-token {value}", launch_file=launch_file),
    )

    shown = [(p.input, p.detail) for p in error.problems]  # type: ignore[attr-defined]
    assert error.exit_code == 2  # type: ignore[attr-defined]
    assert any("not both" in detail for _, detail in shown), shown
    assert any(name == "--launch" and "line 1" in detail for name, detail in shown), shown
    assert leaked(str(error), value) == []
    assert not (arch.root / "pairings").exists()
