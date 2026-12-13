"""``admit``'s license notes say only what the run did (spec 0038 review round 1).

* A license file whose record holds no SHA-256 is noted as "its copy's
  own hash is recorded" only when this run copied it: an already
  admitted run copies nothing and notes nothing about it, and a
  ``--plan`` run says the hash "would be recorded".
* Admit copies license files named ``LICENSE-MODEL`` (a license stem
  followed by ``-`` or ``_``), so a record holding one is not noted as
  having "no license file to copy".

Output is ``click.unstyle``d before substring asserts.
"""

from collections.abc import Callable
from pathlib import Path

import click
import pytest
from license_shapes import NOTICE_REL, copied_paths, license_dest, licensed_shelf
from migrate_shapes import Q4, Q4_REL, build_directory
from pairing_shapes import MMPROJ, MMPROJ_REL, MODEL_ID, NESTED, NESTED_REL, set_record_file
from produced_shapes import (
    COMMAND,
    INPUT_ARG,
    OUTPUT_REL,
    PRODUCED_ID,
    make_output,
    produced_shelf,
    tool_arg,
    version_path,
)
from sources_shapes import file_policy
from typer.testing import CliRunner, Result

from llm_preserver.cli import app

runner = CliRunner()

MODEL_LICENSE_REL = "gguf/LICENSE-MODEL"
MODEL_LICENSE = b"Model license terms, shipped under a suffixed name.\n" * 6


@pytest.fixture
def cli(monkeypatch: pytest.MonkeyPatch) -> Callable[..., Result]:
    """``llm-preserver admit <argv>`` under the test ``file://`` policy."""
    monkeypatch.delenv("LLM_PRESERVER_ARCHIVE", raising=False)

    def invoke(*argv: str) -> Result:
        monkeypatch.setattr("llm_preserver.cli.sources_cmd.URL_POLICY", file_policy())
        return runner.invoke(app, ["admit", *argv])

    return invoke


def argv_for(root: Path, tool: str, local: Path, *extra: str) -> list[str]:
    return [
        PRODUCED_ID,
        "--output",
        f"{local}:{OUTPUT_REL}",
        "--input",
        INPUT_ARG,
        "--tool",
        tool,
        "--command",
        COMMAND,
        *extra,
        str(root),
    ]


def notes(result: Result) -> list[str]:
    """The ``note:`` lines on stderr."""
    return [line for line in click.unstyle(result.stderr).splitlines() if line.startswith("note:")]


def unhashed_notes(result: Result) -> list[str]:
    return [line for line in notes(result) if NOTICE_REL in line]


def test_an_already_admitted_run_notes_no_unhashed_license_copy(
    cli: Callable[..., Result], tmp_path: Path
) -> None:
    arch = licensed_shelf(tmp_path)
    set_record_file(arch.root / "models" / MODEL_ID, NOTICE_REL, sha256=None)
    local = make_output(tmp_path)
    first = cli(*argv_for(arch.root, tool_arg(arch), local))
    assert first.exit_code == 0, click.unstyle(first.output)
    assert unhashed_notes(first), click.unstyle(first.stderr)

    again = cli(*argv_for(arch.root, tool_arg(arch), local))

    assert again.exit_code == 0, click.unstyle(again.output)
    assert "already holds" in click.unstyle(again.output), click.unstyle(again.output)
    assert unhashed_notes(again) == [], click.unstyle(again.stderr)


def test_a_plan_run_says_the_unhashed_copy_s_hash_would_be_recorded(
    cli: Callable[..., Result], tmp_path: Path
) -> None:
    arch = licensed_shelf(tmp_path)
    set_record_file(arch.root / "models" / MODEL_ID, NOTICE_REL, sha256=None)

    result = cli(*argv_for(arch.root, tool_arg(arch), make_output(tmp_path), "--plan"))

    assert result.exit_code == 0, click.unstyle(result.output)
    (line,) = unhashed_notes(result)
    assert "would be recorded" in line, line
    assert "is recorded" not in line.replace("would be recorded", ""), line


def test_a_license_file_named_license_model_is_copied_and_not_noted_as_missing(
    cli: Callable[..., Result], tmp_path: Path
) -> None:
    arch = produced_shelf(tmp_path)
    payload = {Q4_REL: Q4, MMPROJ_REL: MMPROJ, NESTED_REL: NESTED}
    build_directory(
        arch.root, MODEL_ID, [("gguf", MODEL_ID, {**payload, MODEL_LICENSE_REL: MODEL_LICENSE})]
    )

    result = cli(*argv_for(arch.root, tool_arg(arch), make_output(tmp_path)))

    assert result.exit_code == 0, click.unstyle(result.output)
    vdir = version_path(arch.root)
    assert copied_paths(vdir) == [license_dest(MODEL_LICENSE_REL)]
    assert (vdir / license_dest(MODEL_LICENSE_REL)).read_bytes() == MODEL_LICENSE
    assert not any("no license file" in line for line in notes(result)), notes(result)
