"""Names a Windows (SMB) file server will not store as typed.

Found by spec 0038's live check: an archive on an SMB share listed the
stored-aux directory ``recipe/aux/`` as ``recipe/AHY9U3~9/``, because
``AUX`` is a reserved device name on Windows and the server mangles it
in directory listings. Opening ``recipe/aux/<name>`` by name still
worked, so ``show`` and the stored-copy check passed, but ``verify``'s
walk saw an unknown directory and reported drift (exit 5).

These tests pin that no directory name the tool writes inside a version
is reserved, and that a file name the owner chooses for a version
(``--store-aux``, ``--config``) is refused at exit 2 when it is one.
``--aux`` files are recorded by hash only and never become paths, so
their names stay unrestricted.

Expected red: ``llm_preserver.reserved_names`` does not exist yet, the
stored-aux directory is still ``aux``, and reserved names are admitted.
"""

from pathlib import Path

import pytest
from pairing_shapes import Shelf
from produced_shapes import (
    NAMESPACE_DIR,
    admit,
    admit_request,
    make_output,
    produced_shelf,
    refused,
)


@pytest.fixture
def arch(tmp_path: Path) -> Shelf:
    return produced_shelf(tmp_path)


@pytest.fixture
def local(tmp_path: Path) -> Path:
    return make_output(tmp_path)


@pytest.mark.parametrize(
    "name",
    [
        "aux",
        "AUX",
        "aux.gguf",
        "Con.txt",
        "prn",
        "nul.json",
        "com1",
        "COM9.bin",
        "lpt1",
        "lpt9.txt",
        "com\u00b9",
        "LPT\u00b3.bin",
    ],
)
def test_a_windows_reserved_device_name_is_reserved_with_or_without_an_extension(name: str) -> None:
    from llm_preserver.reserved_names import is_windows_reserved

    assert is_windows_reserved(name)


@pytest.mark.parametrize(
    "name",
    [
        "auxiliary",
        "imatrix.gguf",
        "console.txt",
        "com10",
        "com0",
        "lpt",
        "com",
        "nullable.json",
        "licenses",
    ],
)
def test_an_ordinary_name_is_not_reserved(name: str) -> None:
    from llm_preserver.reserved_names import is_windows_reserved

    assert not is_windows_reserved(name)


def test_no_directory_the_tool_writes_inside_a_version_is_reserved() -> None:
    from llm_preserver.produced.recipe import (
        AUX_DIRNAME,
        CONFIGS_DIRNAME,
        LICENSES_DIRNAME,
        RECIPE_DIRNAME,
    )
    from llm_preserver.reserved_names import is_windows_reserved

    names = [RECIPE_DIRNAME, CONFIGS_DIRNAME, AUX_DIRNAME, LICENSES_DIRNAME]
    assert [name for name in names if is_windows_reserved(name)] == []


def test_a_stored_aux_copy_lives_under_recipe_auxiliary() -> None:
    from llm_preserver.produced.recipe import stored_aux_rel

    assert stored_aux_rel("imatrix.gguf") == "recipe/auxiliary/imatrix.gguf"


def _only_problem(error: object, flag: str) -> object:
    (problem,) = error.problems  # type: ignore[attr-defined]
    assert flag in problem.input, problem
    return problem


@pytest.mark.parametrize("name", ["aux.dat", "NUL", "com1.gguf"])
def test_a_stored_aux_input_with_a_reserved_name_is_refused_at_exit_two(
    arch: Shelf, local: Path, tmp_path: Path, name: str
) -> None:
    target = make_output(tmp_path, name, b"calibration\n", subdir="reserved")

    error = refused(arch.root, admit_request(arch, local, store_aux=[target]))

    problem = _only_problem(error, "--store-aux")
    assert (problem.code, error.exit_code) == (2, 2)  # type: ignore[attr-defined]
    assert "reserved" in problem.detail  # type: ignore[attr-defined]
    assert not (arch.root / "models" / NAMESPACE_DIR).exists()


def test_a_config_with_a_reserved_name_is_refused_at_exit_two(
    arch: Shelf, local: Path, tmp_path: Path
) -> None:
    target = make_output(tmp_path, "con.json", b"{}\n", subdir="reserved-config")

    error = refused(arch.root, admit_request(arch, local, configs=[target]))

    problem = _only_problem(error, "--config")
    assert (problem.code, error.exit_code) == (2, 2)  # type: ignore[attr-defined]
    assert "reserved" in problem.detail  # type: ignore[attr-defined]
    assert not (arch.root / "models" / NAMESPACE_DIR).exists()


def test_a_hash_only_aux_input_may_keep_a_reserved_name(
    arch: Shelf, local: Path, tmp_path: Path
) -> None:
    target = make_output(tmp_path, "aux.txt", b"calibration\n", subdir="hash-only")

    result = admit(arch.root, admit_request(arch, local, aux=[target]))

    assert result.exit_code == 0  # type: ignore[attr-defined]


# --- A version 0.5.0 admitted with --store-aux (copies under recipe/aux/). ---


def _legacy_version(tmp_path: Path) -> Shelf:
    """``PRODUCED_ID`` v1 with its stored aux copy where 0.5.0 put it."""
    from produced_shapes import admit_version, version_path
    from stored_aux_shapes import lay_stored_aux

    arch = produced_shelf(tmp_path)
    admit_version(arch, tmp_path)
    vdir = version_path(arch.root)
    lay_stored_aux(vdir)
    (vdir / "recipe" / "auxiliary").rename(vdir / "recipe" / "aux")
    return arch


def test_a_0_5_0_stored_aux_version_reads_as_a_missing_copy_and_an_unrecorded_one(
    tmp_path: Path,
) -> None:
    from produced_shapes import PRODUCED_ID
    from stored_aux_shapes import STORED_NAME

    from llm_preserver.verify.produced import verify_produced

    arch = _legacy_version(tmp_path)

    report = verify_produced(arch.root)

    (check,) = [c for c in report.versions if (c.id, c.version) == (PRODUCED_ID, 1)]
    joined = "\n".join(problem.text for problem in check.problems)
    assert f"recipe/auxiliary/{STORED_NAME}" in joined and "missing" in joined, joined
    assert f"recipe/aux/{STORED_NAME}" in joined and "unrecorded" in joined, joined


def test_a_0_5_0_stored_aux_version_can_be_removed_whole(tmp_path: Path) -> None:
    from produced_shapes import PRODUCED_ID, version_path

    from llm_preserver.remove.execute import execute_removal
    from llm_preserver.remove.produced import plan_version_removal

    arch = _legacy_version(tmp_path)
    vdir = version_path(arch.root)

    execute_removal(arch.root, plan_version_removal(arch.root, PRODUCED_ID, 1))

    assert not vdir.exists()


# --- Owner-chosen paths in a version: --output archived paths and the id's NAME. ---


@pytest.mark.parametrize(
    "archived",
    ["gguf/aux.gguf", "gguf/con/model.gguf", "gguf/sub/NUL", "gguf/lpt1.bin"],
)
def test_an_output_path_with_a_reserved_segment_is_refused_at_exit_two(
    arch: Shelf, local: Path, archived: str
) -> None:
    error = refused(arch.root, admit_request(arch, local, outputs=[f"{local}:{archived}"]))

    problem = _only_problem(error, "--output")
    assert (problem.code, error.exit_code) == (2, 2)  # type: ignore[attr-defined]
    assert "reserved" in problem.detail  # type: ignore[attr-defined]
    assert not (arch.root / "models" / NAMESPACE_DIR).exists()


def test_a_produced_name_that_is_reserved_is_refused_at_exit_two(arch: Shelf, local: Path) -> None:
    produced_id = f"{NAMESPACE_DIR}/nul"

    error = refused(arch.root, admit_request(arch, local, produced_id=produced_id))

    problem = _only_problem(error, produced_id)
    assert (problem.code, error.exit_code) == (2, 2)  # type: ignore[attr-defined]
    assert "reserved" in problem.detail  # type: ignore[attr-defined]
    assert not (arch.root / "models" / NAMESPACE_DIR).exists()


def test_a_reserved_word_inside_a_longer_output_name_is_admitted(arch: Shelf, local: Path) -> None:
    result = admit(
        arch.root, admit_request(arch, local, outputs=[f"{local}:gguf/auxiliary-model.gguf"])
    )

    assert result.exit_code == 0  # type: ignore[attr-defined]
