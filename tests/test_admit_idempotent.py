"""Identical re-admission is a no-op (spec 0036 criterion 13).

When an existing version has the same recipe content and the same
output paths and hashes, ``admit`` reports that version (exit 0,
``already_admitted``) and writes and copies nothing: the local outputs
are hashed in place and compared first. "The same recipe content"
ignores every reference's schema stamp (the input records' and the
tool commit's) and the license text, which change when an input record
is re-saved or a later tool stamps a newer ``sources.json``, so neither
upgrade duplicates a version. The match checks the archived outputs by
size only, so an already-admitted result puts ``verify`` in ``next``.
A matching version whose outputs are missing or resized is not
"already admitted": a new version is written and the result names the
damaged one, with ``verify`` in ``next``. A different recipe, or the
same bytes under a different archived path, makes a new version;
different output bytes under the same recipe are pinned in
``test_admit.py``.

Seams: output hashing is observed through the late-bound
``llm_preserver.hashing.sha256_of`` staging uses, and copying through
``shutil.copyfileobj``.

Expected red (review round 1 fixes): a damaged match reports
"already admitted"; a re-saved or re-spelled input record makes v2; an
identical retry copies into staging and hashes the staged copy
(behavior-level ``AssertionError``s). Round 2: a newer tool-reference
schema stamp makes v2 (``matches_recipe_of`` is None), and an
already-admitted result has an empty ``next``.
"""

import json
import re
import shutil
from pathlib import Path

import click
import pytest
from migrate_shapes import tree_snapshot
from pairing_shapes import MODEL_ID, Shelf
from produced_shapes import (
    COMMAND,
    LICENSE,
    OUTPUT,
    OUTPUT_REL,
    PRODUCED_ID,
    admit,
    admit_cli,
    admit_request,
    edit_hub_record,
    make_output,
    produced_shelf,
    read_json,
    unlock,
    version_path,
)


@pytest.fixture
def arch(tmp_path: Path) -> Shelf:
    return produced_shelf(tmp_path)


def test_an_identical_re_admission_returns_the_existing_version_and_writes_nothing(
    arch: Shelf, tmp_path: Path
) -> None:
    first = admit(arch.root, admit_request(arch, make_output(tmp_path), note="q4 for the laptop"))
    before = tree_snapshot(arch.root / "models")
    marker = (arch.root / "archive.json").read_bytes()
    retry = make_output(tmp_path, "copy.gguf", OUTPUT, subdir="retry")  # same bytes, new place

    again = admit(arch.root, admit_request(arch, retry, note="q4 for the laptop"))

    assert (again.version, again.exit_code) == (1, 0)  # type: ignore[attr-defined]
    assert again.recipe_sha256 == first.recipe_sha256  # type: ignore[attr-defined]
    assert Path(again.path).resolve() == version_path(arch.root, 1).resolve()  # type: ignore[attr-defined]
    assert not version_path(arch.root, 2).exists()
    assert tree_snapshot(arch.root / "models") == before
    assert (arch.root / "archive.json").read_bytes() == marker


@pytest.mark.parametrize(
    "change",
    [
        {"note": "a second run"},
        {"command": COMMAND + " --pure"},
        {"reproducible": "deterministic"},
        {"archived": "gguf/renamed-Q4_K_M.gguf"},
    ],
    ids=["different-note", "different-command", "different-reproducible", "different-path"],
)
def test_identical_output_bytes_under_a_different_recipe_or_path_make_a_new_version(
    arch: Shelf, tmp_path: Path, change: dict[str, str]
) -> None:
    local = make_output(tmp_path)
    admit(arch.root, admit_request(arch, local))
    archived = change.get("archived", OUTPUT_REL)
    overrides = {key: value for key, value in change.items() if key != "archived"}

    again = admit(
        arch.root, admit_request(arch, local, outputs=[f"{local}:{archived}"], **overrides)
    )

    assert again.version == 2  # type: ignore[attr-defined]
    assert (version_path(arch.root, 2) / archived).read_bytes() == OUTPUT


# --- Identity ignores what a record re-save changes. ---


def _resave_hub_record(root: Path) -> None:
    """Re-save ``MODEL_ID``'s record as any later write does (it stamps the current schema)."""
    from llm_preserver.records import load_record, save_record

    model_dir = root / "models" / MODEL_ID
    unlock(model_dir / "model-record.json")
    save_record(load_record(model_dir), model_dir)
    assert read_json(model_dir / "model-record.json")["record_schema_version"] > 6


def _respell_license(root: Path) -> None:
    edit_hub_record(root, license=LICENSE.title())  # apache-2.0 -> Apache-2.0


@pytest.mark.parametrize(
    "change", [_resave_hub_record, _respell_license], ids=["record-resaved", "license-respelled"]
)
def test_an_input_record_change_outside_the_pins_is_still_the_same_recipe(
    arch: Shelf, tmp_path: Path, change: object
) -> None:
    edit_hub_record(arch.root, record_schema_version=6)  # left by the previous tool
    local = make_output(tmp_path)
    admit(arch.root, admit_request(arch, local))
    change(arch.root)  # type: ignore[operator]
    before = tree_snapshot(arch.root / "models")

    planned = admit(arch.root, admit_request(arch, local), plan=True)
    again = admit(arch.root, admit_request(arch, local))

    assert planned.to_dict()["matches_recipe_of"] == 1  # type: ignore[attr-defined]
    assert (again.version, again.already_admitted, again.exit_code) == (1, True, 0)  # type: ignore[attr-defined]
    assert not version_path(arch.root, 2).exists()
    assert tree_snapshot(arch.root / "models") == before


def test_a_newer_sources_schema_stamp_on_the_tool_is_still_the_same_recipe(
    arch: Shelf, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import llm_preserver.produced.admit as admit_module

    local = make_output(tmp_path)
    admit(arch.root, admit_request(arch, local))
    stamp = admit_module.SOURCES_SCHEMA_VERSION
    monkeypatch.setattr(admit_module, "SOURCES_SCHEMA_VERSION", stamp + 1)  # a later tool
    before = tree_snapshot(arch.root / "models")

    planned = admit(arch.root, admit_request(arch, local), plan=True)
    again = admit(arch.root, admit_request(arch, local))

    assert planned.to_dict()["matches_recipe_of"] == 1  # type: ignore[attr-defined]
    assert (again.version, again.already_admitted, again.exit_code) == (1, True, 0)  # type: ignore[attr-defined]
    assert tree_snapshot(arch.root / "models") == before


# --- An identical retry copies nothing. ---


def test_an_identical_retry_hashes_the_outputs_in_place_and_copies_nothing(
    arch: Shelf, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from llm_preserver import hashing

    local = make_output(tmp_path, content=OUTPUT * 50_000)  # about 1 MiB
    admit(arch.root, admit_request(arch, local))
    real_hash, real_copy = hashing.sha256_of, shutil.copyfileobj
    hashed: list[Path] = []
    copied: list[str] = []

    def recording_hash(path: Path, progress: object = None) -> str:
        hashed.append(Path(path).resolve())
        return real_hash(path, progress)  # type: ignore[arg-type]

    def recording_copy(source: object, target: object, *args: object) -> None:
        copied.append(str(getattr(target, "name", target)))
        real_copy(source, target, *args)  # type: ignore[arg-type]

    monkeypatch.setattr(hashing, "sha256_of", recording_hash)
    monkeypatch.setattr(shutil, "copyfileobj", recording_copy)

    again = admit(arch.root, admit_request(arch, local))

    staging = (arch.root / ".staging").resolve()
    assert again.already_admitted is True  # type: ignore[attr-defined]
    assert local.resolve() in hashed, hashed
    assert [path for path in hashed if path.is_relative_to(staging)] == []
    assert [target for target in copied if ".staging" in target] == []


def test_an_identical_retry_envelope_says_already_admitted_and_not_written(
    arch: Shelf, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    local = make_output(tmp_path)
    admit(arch.root, admit_request(arch, local))

    result = admit_cli(monkeypatch, arch, local, "--json")

    assert result.exit_code == 0, click.unstyle(result.output)  # type: ignore[attr-defined]
    data = json.loads(result.stdout)["data"]  # type: ignore[attr-defined]
    assert (data["version"], data["already_admitted"], data["written"]) == (1, True, False)


def test_an_already_admitted_result_puts_verify_in_next(
    arch: Shelf, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The identical check confirms the archived outputs by size only; verify re-hashes them.
    local = make_output(tmp_path)
    admit(arch.root, admit_request(arch, local))

    result = admit_cli(monkeypatch, arch, local, "--json")

    assert result.exit_code == 0, click.unstyle(result.output)  # type: ignore[attr-defined]
    doc = json.loads(result.stdout)  # type: ignore[attr-defined]
    assert doc["data"]["already_admitted"] is True
    argvs = [step["argv"] for step in doc["next"]]
    assert any(argv[1:4] == ["verify", "--repo", PRODUCED_ID] for argv in argvs), argvs


# --- A matching version with damaged outputs is not "already admitted". ---


def _damage(version_dir: Path, how: str) -> Path:
    target = version_dir / OUTPUT_REL
    unlock(target)
    if how == "missing":
        target.unlink()
    else:
        target.write_bytes(OUTPUT + b" and more")
    return target


@pytest.mark.parametrize("how", ["missing", "resized"])
def test_a_matching_version_with_damaged_outputs_gets_a_new_version_beside_it(
    arch: Shelf, tmp_path: Path, how: str
) -> None:
    local = make_output(tmp_path)
    admit(arch.root, admit_request(arch, local))
    damaged = _damage(version_path(arch.root, 1), how)

    again = admit(arch.root, admit_request(arch, local))

    assert (again.version, again.already_admitted) == (2, False)  # type: ignore[attr-defined]
    assert (version_path(arch.root, 2) / OUTPUT_REL).read_bytes() == OUTPUT
    assert damaged.exists() == (how == "resized")  # the damaged version is never rewritten


def test_a_new_version_over_a_damaged_match_names_it_with_verify_next(
    arch: Shelf, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    local = make_output(tmp_path)
    admit(arch.root, admit_request(arch, local))
    _damage(version_path(arch.root, 1), "missing")

    result = admit_cli(monkeypatch, arch, local, "--json")

    assert result.exit_code == 0, click.unstyle(result.output)  # type: ignore[attr-defined]
    doc = json.loads(result.stdout)  # type: ignore[attr-defined]
    assert (doc["data"]["version"], doc["data"]["already_admitted"]) == (2, False)
    assert re.search(r"\bv1\b", doc["message"] + json.dumps(doc["data"])), doc
    argvs = [step["argv"] for step in doc["next"]]
    assert any(argv[1:4] == ["verify", "--repo", PRODUCED_ID] for argv in argvs), argvs
