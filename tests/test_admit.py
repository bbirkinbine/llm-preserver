"""``admit``: a produced version lands whole (spec 0036 criteria 10, 12, 15, 16).

API pinned here through ``produced_shapes`` (see its docstring):
``llm_preserver.produced.admit.admit(root, request, *, plan, policy,
on_event) -> AdmitResult``. A version lands at
``models/@NAMESPACE/NAME/v<N>/`` holding ``model-record.json``,
``MODEL-RECORD.md``, ``recipe/recipe.json``, ``recipe/configs/``, its
outputs under their format directories, and ``manifest-sha256.txt``.
Outputs are copied (``LOCAL`` stays), hashed from the staged copy
(through the late-bound ``llm_preserver.hashing.sha256_of`` seam),
and locked ``a-w``. The refusals live in ``test_admit_checks.py``; the
recipe's content in ``test_recipe.py``.

Pass 2 (criteria 2, 4): an id differing from an archived ``@`` id only
by case is refused on every filesystem, naming the archived spelling;
the tool commit is pinned as ``pair add`` pins its engine
(``refs/llm-preserver/pinned/<sha>``), and a pin whose submodule
closure needs a failed fetch still admits the version, exiting 4.

Expected red (test-first, pass 2): today a case-only variant is admitted
(pytest's ``DID NOT RAISE``) and the tool commit is not pinned (a
behavior-level ``AssertionError`` / ``KeyError``).
"""

import hashlib
from pathlib import Path

import pytest
from git_shapes import refs_of
from migrate_shapes import sha256_hex, tree_snapshot
from pairing_shapes import Shelf, partial_engine
from produced_shapes import (
    OUTPUT,
    OUTPUT_REL,
    PRODUCED_ID,
    admit,
    admit_request,
    make_output,
    produced_shelf,
    read_record,
    refused,
    version_path,
)
from sources_shapes import pin_ref, read_marker, source_dir

from llm_preserver.records import load_record


@pytest.fixture
def arch(tmp_path: Path) -> Shelf:
    return produced_shelf(tmp_path)


def recipe_bytes(version_dir: Path) -> bytes:
    return (version_dir / "recipe" / "recipe.json").read_bytes()


def test_a_first_admission_lands_as_v1_with_every_part_of_a_version(
    arch: Shelf, tmp_path: Path
) -> None:
    local = make_output(tmp_path)

    result = admit(arch.root, admit_request(arch, local))

    vdir = version_path(arch.root, 1)
    assert (result.id, result.version, result.exit_code) == (PRODUCED_ID, 1, 0)  # type: ignore[attr-defined]
    assert Path(result.path).resolve() == vdir.resolve()  # type: ignore[attr-defined]
    for name in ("model-record.json", "MODEL-RECORD.md", "recipe/recipe.json"):
        assert (vdir / name).is_file(), name
    assert (vdir / "manifest-sha256.txt").is_file()
    assert (vdir / "recipe" / "configs").is_dir()
    assert (vdir / OUTPUT_REL).read_bytes() == OUTPUT
    assert local.read_bytes() == OUTPUT  # copied, never moved


def test_an_admitted_output_is_locked_like_pulled_payload(arch: Shelf, tmp_path: Path) -> None:
    admit(arch.root, admit_request(arch, make_output(tmp_path)))

    assert (version_path(arch.root) / OUTPUT_REL).stat().st_mode & 0o222 == 0


def test_the_record_marks_the_outputs_produced_and_names_version_and_recipe(
    arch: Shelf, tmp_path: Path
) -> None:
    result = admit(arch.root, admit_request(arch, make_output(tmp_path)))

    vdir = version_path(arch.root)
    record = read_record(vdir)
    recipe_sha = hashlib.sha256(recipe_bytes(vdir)).hexdigest()
    assert record["produced"]["version"] == 1
    assert record["produced"]["recipe_sha256"] == recipe_sha == result.recipe_sha256  # type: ignore[attr-defined]
    (artifact,) = record["artifacts"]
    assert (artifact["format"], artifact["provenance"]) == ("gguf", "produced")
    (entry,) = artifact["files"]
    assert (entry["path"], entry["provenance"]) == (OUTPUT_REL, "produced")
    assert (entry["sha256"], entry["size"]) == (sha256_hex(OUTPUT), len(OUTPUT))
    loaded = load_record(vdir)  # a record every reader already understands
    assert loaded.artifacts[0].files[0].sha256 == sha256_hex(OUTPUT)


def test_the_record_gets_one_artifact_per_format_directory(arch: Shelf, tmp_path: Path) -> None:
    outputs = {
        "gguf/a-Q4_K_M.gguf": b"first gguf",
        "gguf/a-Q8_0.gguf": b"second gguf",
        "mlx/model.safetensors": b"mlx weights",
    }
    texts = [
        f"{make_output(tmp_path, rel.replace('/', '-'), content)}:{rel}"
        for rel, content in outputs.items()
    ]

    admit(arch.root, admit_request(arch, tmp_path, outputs=texts))

    vdir = version_path(arch.root)
    by_format = {
        artifact["format"]: sorted(entry["path"] for entry in artifact["files"])
        for artifact in read_record(vdir)["artifacts"]
    }
    assert by_format == {
        "gguf": ["gguf/a-Q4_K_M.gguf", "gguf/a-Q8_0.gguf"],
        "mlx": ["mlx/model.safetensors"],
    }
    for rel, content in outputs.items():
        assert (vdir / rel).read_bytes() == content


def test_outputs_are_hashed_from_the_staged_copy_never_from_local(
    arch: Shelf, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from llm_preserver import hashing

    real = hashing.sha256_of
    hashed: list[Path] = []

    def recording(path: Path, progress: object = None) -> str:
        hashed.append(Path(path).resolve())
        return real(path, progress)  # type: ignore[arg-type]

    monkeypatch.setattr(hashing, "sha256_of", recording)
    local = make_output(tmp_path)

    admit(arch.root, admit_request(arch, local))

    staging = (arch.root / ".staging").resolve()
    assert local.resolve() not in hashed
    assert any(path.is_relative_to(staging) for path in hashed), hashed


def test_the_manifest_lists_every_output_with_its_sha256(arch: Shelf, tmp_path: Path) -> None:
    admit(arch.root, admit_request(arch, make_output(tmp_path)))

    manifest = (version_path(arch.root) / "manifest-sha256.txt").read_text(encoding="utf-8")
    assert f"{sha256_hex(OUTPUT)}  {OUTPUT_REL}" in manifest.splitlines()


def test_the_output_split_is_at_the_last_colon(arch: Shelf, tmp_path: Path) -> None:
    local = make_output(tmp_path, subdir="runs:2026-12-12")

    admit(arch.root, admit_request(arch, local))

    assert (version_path(arch.root) / OUTPUT_REL).read_bytes() == OUTPUT


def test_the_first_admission_raises_the_marker_to_four(arch: Shelf, tmp_path: Path) -> None:
    assert read_marker(arch.root)["schema_version"] == 3  # precondition: a sources archive

    admit(arch.root, admit_request(arch, make_output(tmp_path)))

    assert read_marker(arch.root) == {
        "tool": "llm-preserver",
        "schema_version": 4,
        "min_reader_version": 4,
    }


def test_a_new_admission_takes_the_next_version_and_never_rewrites_the_last(
    arch: Shelf, tmp_path: Path
) -> None:
    admit(arch.root, admit_request(arch, make_output(tmp_path)))
    first = tree_snapshot(version_path(arch.root, 1))

    again = admit(
        arch.root, admit_request(arch, make_output(tmp_path, "re.gguf", b"requantized bytes"))
    )

    assert again.version == 2  # type: ignore[attr-defined]
    assert (version_path(arch.root, 2) / OUTPUT_REL).read_bytes() == b"requantized bytes"
    assert tree_snapshot(version_path(arch.root, 1)) == first


def test_an_admission_leaves_nothing_in_staging(arch: Shelf, tmp_path: Path) -> None:
    admit(arch.root, admit_request(arch, make_output(tmp_path)))

    leaf = arch.root / ".staging" / "@acme" / "tiny-chat-q4"
    leftovers = sorted(p.name for p in leaf.iterdir() if p.is_dir()) if leaf.is_dir() else []
    assert leftovers == []


@pytest.mark.parametrize(
    "spelling", ["@ACME/tiny-chat-q4", "@acme/Tiny-Chat-Q4", "@Acme/TINY-CHAT-Q4"]
)
def test_an_id_differing_only_by_case_from_an_archived_one_is_refused_naming_it(
    arch: Shelf, tmp_path: Path, spelling: str
) -> None:
    admit(arch.root, admit_request(arch, make_output(tmp_path)))
    before = tree_snapshot(arch.root / "models")
    other = make_output(tmp_path, "other.gguf", b"other bytes")

    error = refused(arch.root, admit_request(arch, other, produced_id=spelling))

    assert error.exit_code == 2  # type: ignore[attr-defined]
    problems = error.problems  # type: ignore[attr-defined]
    assert any(PRODUCED_ID in f"{p.input} {p.detail}" for p in problems), problems
    assert tree_snapshot(arch.root / "models") == before


def test_the_tool_commit_is_pinned_as_pair_add_pins_its_engine(arch: Shelf, tmp_path: Path) -> None:
    result = admit(arch.root, admit_request(arch, make_output(tmp_path)))

    assert result.exit_code == 0  # type: ignore[attr-defined]
    assert refs_of(source_dir(arch.root, arch.engine))[pin_ref(arch.engine_sha)] == arch.engine_sha


def test_a_partial_tool_closure_still_admits_the_version_and_exits_four(
    arch: Shelf, tmp_path: Path
) -> None:
    url, sha = partial_engine(tmp_path, arch.root)

    result = admit(arch.root, admit_request(arch, make_output(tmp_path), tool=f"{url}@{sha}"))

    assert result.exit_code == 4  # type: ignore[attr-defined]
    assert (version_path(arch.root) / OUTPUT_REL).read_bytes() == OUTPUT
    assert read_record(version_path(arch.root))["produced"]["version"] == 1
