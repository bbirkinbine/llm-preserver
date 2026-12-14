"""CLI wiring for ``admit`` (spec 0036 criterion 1).

The rules are pinned at the library level (``test_admit*.py``,
``test_recipe.py``); these tests check only the wiring. ``admit
@NAMESPACE/NAME --output LOCAL:ARCHIVED ... --input PATH ... --tool
URL@SHA (--command TEXT | --command-file FILE) [--note TEXT] [--plan]
[--json] [ARCHIVE]`` writes one ADR 0005 envelope (schema
``llm-preserver.admit/1``; ``data`` is ``AdmitResult.to_dict()``, at
least ``id``, ``version``, ``path``, ``recipe_sha256``, ``plan``; a
refusal's ``data.problems`` lists ``{code, input, detail}``). ``ARCHIVE``
falls back to ``LLM_PRESERVER_ARCHIVE``. Exit codes match with and
without ``--json``.

The ``file://`` seam is ``llm_preserver.cli.sources_cmd.URL_POLICY``,
as for ``pair add``. Output is ``click.unstyle``d before substring
asserts.

Expected red (test-first): no ``admit`` command yet (Click usage error,
exit 2; a behavior-level AssertionError on the exit code or envelope).
Spec 0038 pass 2: no ``--store-aux`` option yet (Click usage error, exit
2; the AssertionError on the exit code). Pass 3: no license file is
copied, listed, planned or noted (``KeyError`` on the envelope's
``license_files`` / ``models_without_license_files``, or the
AssertionError on the missing line).
"""

import hashlib
import json
from collections.abc import Callable
from pathlib import Path

import click
import pytest
from license_shapes import COPIED, NOTICE_REL, copied_entries, license_dest, licensed_shelf
from migrate_shapes import Q4_REL, tree_snapshot
from pairing_shapes import MODEL_ID, Shelf, set_record_file
from produced_shapes import (
    COMMAND,
    INPUT_ARG,
    OUTPUT_REL,
    PRODUCED_ID,
    make_output,
    produced_shelf,
    read_recipe,
    tool_arg,
    version_path,
)
from sources_shapes import file_policy
from stored_aux_shapes import stored_aux_listing
from typer.testing import CliRunner, Result

from llm_preserver.cli import app

runner = CliRunner()


@pytest.fixture
def cli(monkeypatch: pytest.MonkeyPatch) -> Callable[..., Result]:
    """``llm-preserver admit <argv>`` under the test ``file://`` policy."""
    monkeypatch.delenv("LLM_PRESERVER_ARCHIVE", raising=False)

    def invoke(*argv: str, env: dict[str, str] | None = None) -> Result:
        monkeypatch.setattr("llm_preserver.cli.sources_cmd.URL_POLICY", file_policy())
        return runner.invoke(app, ["admit", *argv], env=env)

    return invoke


@pytest.fixture
def arch(tmp_path: Path) -> Shelf:
    return produced_shelf(tmp_path)


def envelope(result: Result) -> dict:
    assert result.stdout.lstrip().startswith("{"), click.unstyle(result.output)
    loaded: dict = json.loads(result.stdout)
    return loaded


def admit_argv(arch: Shelf, local: Path, *extra: str, archive: Path | None = None) -> list[str]:
    argv = [
        PRODUCED_ID,
        "--output",
        f"{local}:{OUTPUT_REL}",
        "--input",
        INPUT_ARG,
        "--tool",
        tool_arg(arch),
        *extra,
    ]
    return [*argv, str(archive)] if archive is not None else argv


def test_admit_json_writes_one_envelope_and_the_version(
    cli: Callable[..., Result], arch: Shelf, tmp_path: Path
) -> None:
    local = make_output(tmp_path)

    result = cli(*admit_argv(arch, local, "--command", COMMAND, "--json", archive=arch.root))

    assert result.exit_code == 0, result.output
    doc = envelope(result)
    assert doc["schema"] == "llm-preserver.admit/1"
    assert (doc["ok"], doc["exit_code"], doc["fault_domain"]) == (True, 0, "success")
    data = doc["data"]
    vdir = version_path(arch.root, 1)
    recipe_sha = hashlib.sha256((vdir / "recipe" / "recipe.json").read_bytes()).hexdigest()
    assert (data["id"], data["version"], data["plan"]) == (PRODUCED_ID, 1, False)
    assert data["recipe_sha256"] == recipe_sha
    assert Path(data["path"]).resolve() == vdir.resolve()
    assert read_recipe(vdir)["command"] == COMMAND


def test_admit_reads_the_archive_from_the_environment_and_the_command_from_a_file(
    cli: Callable[..., Result], arch: Shelf, tmp_path: Path
) -> None:
    command_file = tmp_path / "quantize.sh"
    command_file.write_text("./llama-quantize in.gguf out.gguf Q4_K_M\n", encoding="utf-8")

    result = cli(
        *admit_argv(arch, make_output(tmp_path), "--command-file", str(command_file)),
        env={"LLM_PRESERVER_ARCHIVE": str(arch.root)},
    )

    assert result.exit_code == 0, result.output
    stored = read_recipe(version_path(arch.root, 1))["command"]
    assert stored == "./llama-quantize in.gguf out.gguf Q4_K_M"
    assert PRODUCED_ID in click.unstyle(result.output)


def test_admit_refusal_exits_the_same_either_way_and_lists_problems(
    cli: Callable[..., Result], arch: Shelf, tmp_path: Path
) -> None:
    (arch.root / "models" / MODEL_ID / Q4_REL).write_bytes(b"truncated")
    local = make_output(tmp_path)
    before = tree_snapshot(arch.root / "models")

    as_json = cli(*admit_argv(arch, local, "--command", COMMAND, "--json", archive=arch.root))
    as_text = cli(*admit_argv(arch, local, "--command", COMMAND, archive=arch.root))

    assert as_json.exit_code == as_text.exit_code == 5, as_json.output
    doc = envelope(as_json)
    assert (doc["ok"], doc["exit_code"], doc["fault_domain"]) == (False, 5, "integrity")
    (problem,) = doc["data"]["problems"]
    assert set(problem) >= {"code", "input", "detail"}
    assert problem["code"] == 5
    assert "--input" in problem["input"]
    text = click.unstyle(as_text.output)
    assert "--input" in text
    assert Q4_REL in text
    assert tree_snapshot(arch.root / "models") == before


def test_admit_input_problems_exit_two_naming_the_flag(
    cli: Callable[..., Result], arch: Shelf, tmp_path: Path
) -> None:
    local = make_output(tmp_path)

    result = cli(*admit_argv(arch, local, "--json", archive=arch.root))  # no --command

    assert result.exit_code == 2, result.output
    doc = envelope(result)
    assert (doc["ok"], doc["exit_code"], doc["fault_domain"]) == (False, 2, "user-input")
    assert any("--command" in p["input"] for p in doc["data"]["problems"])
    assert not version_path(arch.root, 1).exists()


def test_admit_passes_configs_aux_inputs_and_reproducible_through(
    cli: Callable[..., Result], arch: Shelf, tmp_path: Path
) -> None:
    config = make_output(tmp_path, "merge.yaml", b"merge_method: slerp\n", subdir="cfg")
    aux = make_output(tmp_path, "imatrix.dat", b"calibration bytes", subdir="cal")
    extra = ["--command", COMMAND, "--config", str(config), "--aux", str(aux)]

    result = cli(
        *admit_argv(arch, make_output(tmp_path), *extra, "--reproducible", "deterministic"),
        str(arch.root),
    )

    assert result.exit_code == 0, click.unstyle(result.output)
    vdir = version_path(arch.root, 1)
    recipe = read_recipe(vdir)
    assert [c["name"] for c in recipe["configs"]] == ["merge.yaml"]
    assert [(a["name"], a["stored"]) for a in recipe["aux"]] == [("imatrix.dat", False)]
    assert recipe["reproducible"] == "deterministic"
    assert (vdir / "recipe" / "configs" / "merge.yaml").read_bytes() == b"merge_method: slerp\n"


def test_admit_store_aux_stores_the_file_and_lists_it_in_the_json_payload(
    cli: Callable[..., Result], arch: Shelf, tmp_path: Path
) -> None:
    # Spec 0038 criteria 2, 8: the rules live in test_admit_store_aux.py.
    stored = make_output(tmp_path, "calibration.txt", b"calibration text\n", subdir="cal")
    extra = ["--command", COMMAND, "--store-aux", str(stored), "--json"]

    result = cli(*admit_argv(arch, make_output(tmp_path), *extra, archive=arch.root))

    assert result.exit_code == 0, click.unstyle(result.output)
    vdir = version_path(arch.root, 1)
    assert (vdir / "recipe" / "auxiliary" / "calibration.txt").read_bytes() == b"calibration text\n"
    assert [(a["name"], a["stored"]) for a in read_recipe(vdir)["aux"]] == [
        ("calibration.txt", True)
    ]
    assert envelope(result)["data"]["stored_aux"] == [
        stored_aux_listing("calibration.txt", b"calibration text\n")
    ]


def test_admit_on_a_directory_that_is_not_an_archive_exits_one(
    cli: Callable[..., Result], arch: Shelf, tmp_path: Path
) -> None:
    plain = tmp_path / "plain"
    plain.mkdir()

    result = cli(
        *admit_argv(arch, make_output(tmp_path), "--command", COMMAND, "--json", archive=plain)
    )

    assert result.exit_code == 1, result.output
    assert envelope(result)["ok"] is False
    assert list(plain.iterdir()) == []


def test_admit_json_lists_the_license_files_it_copied(
    cli: Callable[..., Result], tmp_path: Path
) -> None:
    # Spec 0038 criteria 3, 8: the rules live in test_admit_license_files.py.
    licensed = licensed_shelf(tmp_path)

    result = cli(
        *admit_argv(
            licensed, make_output(tmp_path), "--command", COMMAND, "--json", archive=licensed.root
        )
    )

    assert result.exit_code == 0, click.unstyle(result.output)
    data = envelope(result)["data"]
    assert sorted(data["license_files"], key=lambda e: e["stored_as"]) == copied_entries()
    assert data["models_without_license_files"] == []
    vdir = version_path(licensed.root, 1)
    assert all((vdir / license_dest(rel)).read_bytes() == COPIED[rel] for rel in COPIED)


def test_admit_notes_an_input_model_without_license_files_on_stderr_and_in_json(
    cli: Callable[..., Result], arch: Shelf, tmp_path: Path
) -> None:
    # Spec 0038 criterion 3: arch's acme/tiny-chat record holds no license file.
    result = cli(
        *admit_argv(arch, make_output(tmp_path), "--command", COMMAND, "--json", archive=arch.root)
    )

    assert result.exit_code == 0, click.unstyle(result.output)
    notes = [line for line in click.unstyle(result.stderr).splitlines() if line.startswith("note:")]
    assert any(MODEL_ID in line for line in notes), click.unstyle(result.stderr)
    assert envelope(result)["data"]["models_without_license_files"] == [MODEL_ID]


def test_admit_plan_prints_each_license_file_it_would_copy_with_its_destination(
    cli: Callable[..., Result], tmp_path: Path
) -> None:
    licensed = licensed_shelf(tmp_path)
    before = tree_snapshot(licensed.root)

    result = cli(
        *admit_argv(
            licensed, make_output(tmp_path), "--command", COMMAND, "--plan", archive=licensed.root
        )
    )

    out = click.unstyle(result.output)
    assert result.exit_code == 0, out
    for rel in COPIED:
        assert any(license_dest(rel) in line for line in out.splitlines()), (rel, out)
    assert tree_snapshot(licensed.root) == before


def test_admit_notes_a_license_file_its_record_holds_no_hash_for(
    cli: Callable[..., Result], tmp_path: Path
) -> None:
    # Spec 0038 criterion 13: copied, staged hash recorded, and a note says it was not checked.
    licensed = licensed_shelf(tmp_path)
    set_record_file(licensed.root / "models" / MODEL_ID, NOTICE_REL, sha256=None)

    result = cli(
        *admit_argv(licensed, make_output(tmp_path), "--command", COMMAND, archive=licensed.root)
    )

    assert result.exit_code == 0, click.unstyle(result.output)
    notes = [line for line in click.unstyle(result.stderr).splitlines() if line.startswith("note:")]
    assert any(NOTICE_REL in line for line in notes), click.unstyle(result.stderr)
