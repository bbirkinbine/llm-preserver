"""``admit`` refusals: every input checked first, all at once (spec 0036 1-5, 10, 11).

A refused ``admit`` raises a ``SourceError`` carrying ``problems``
(each ``Problem(code, input, detail)``; ``input`` names the flag and its
argument), ``exit_code`` (5 when any problem is 5, else 2) and
``next_steps`` (see ``produced_shapes``). Nothing is written on a
refusal: no version, no staging leaf, no marker change. An archive
fault (not an archive) is exit 1.

Expected red (test-first): ``llm_preserver.produced`` does not exist
(ModuleNotFoundError naming the planned module).
"""

from pathlib import Path

import pytest
from git_shapes import make_upstream
from migrate_shapes import Q4_REL, tree_snapshot
from pairing_shapes import MODEL_ID, Shelf, set_record_file
from produced_shapes import (
    INPUT_ARG,
    OUTPUT_REL,
    admit,
    admit_request,
    make_output,
    produced_shelf,
    refused,
    version_path,
)

MIB = 1024 * 1024
FLAGS = ("--output", "--input", "--tool", "--command", "--command-file")


@pytest.fixture
def arch(tmp_path: Path) -> Shelf:
    return produced_shelf(tmp_path)


@pytest.fixture
def local(tmp_path: Path) -> Path:
    return make_output(tmp_path)


def only_problem(error: object, *named: str) -> object:
    """The refusal's single problem; its ``input`` names everything in ``named``."""
    (problem,) = error.problems  # type: ignore[attr-defined]
    for text in named:
        assert text in problem.input, f"{text!r} not in {problem.input!r}"
    return problem


def next_argv(error: object) -> list[list[str]]:
    return [list(step.argv) for step in error.next_steps]  # type: ignore[attr-defined]


def archived(arch: Shelf, rel: str = Q4_REL) -> Path:
    return arch.root / "models" / MODEL_ID / rel


@pytest.mark.parametrize("bad_id", ["acme/tiny-chat", "@acme/tiny/chat", "@-acme/tiny", "@acme"])
def test_an_id_outside_the_rule_is_refused_at_exit_two(
    arch: Shelf, local: Path, bad_id: str
) -> None:
    error = refused(arch.root, admit_request(arch, local, produced_id=bad_id))

    assert (only_problem(error, bad_id).code, error.exit_code) == (2, 2)  # type: ignore[attr-defined]
    assert not (arch.root / "models" / "@acme").exists()


@pytest.mark.parametrize("field", ["outputs", "inputs"])
def test_at_least_one_output_and_one_input_are_required(
    arch: Shelf, local: Path, field: str
) -> None:
    flag = "--output" if field == "outputs" else "--input"

    error = refused(arch.root, admit_request(arch, local, **{field: []}))

    assert (only_problem(error, flag).code, error.exit_code) == (2, 2)  # type: ignore[attr-defined]


@pytest.mark.parametrize(
    "archived_path",
    [
        "tiny-chat-mine.gguf",  # no format directory
        "exl3/model.safetensors",  # a format the record schema does not know
        "gguf/",
        "/gguf/x.gguf",
        "gguf/../x.gguf",
        "gguf/sub/../../x.gguf",
        "gguf/x\x07.gguf",
    ],
)
def test_an_archived_path_outside_a_known_format_directory_is_refused(
    arch: Shelf, local: Path, archived_path: str
) -> None:
    error = refused(arch.root, admit_request(arch, local, outputs=[f"{local}:{archived_path}"]))

    assert (only_problem(error, "--output").code, error.exit_code) == (2, 2)  # type: ignore[attr-defined]


@pytest.mark.parametrize("kind", ["missing", "symlink", "directory", "no-colon"])
def test_a_local_output_that_is_not_a_regular_file_is_refused(
    arch: Shelf, local: Path, tmp_path: Path, kind: str
) -> None:
    if kind == "missing":
        text = f"{tmp_path / 'nowhere.gguf'}:{OUTPUT_REL}"
    elif kind == "symlink":
        link = tmp_path / "link.gguf"
        link.symlink_to(local)
        text = f"{link}:{OUTPUT_REL}"
    elif kind == "directory":
        text = f"{local.parent}:{OUTPUT_REL}"
    else:
        text = str(local)

    error = refused(arch.root, admit_request(arch, local, outputs=[text]))

    assert (only_problem(error, "--output").code, error.exit_code) == (2, 2)  # type: ignore[attr-defined]


def test_the_same_archived_path_twice_is_refused(arch: Shelf, local: Path, tmp_path: Path) -> None:
    other = make_output(tmp_path, "other.gguf", b"other bytes")
    outputs = [f"{local}:{OUTPUT_REL}", f"{other}:{OUTPUT_REL}"]

    error = refused(arch.root, admit_request(arch, local, outputs=outputs))

    assert (only_problem(error, "--output", OUTPUT_REL).code, error.exit_code) == (2, 2)  # type: ignore[attr-defined]


@pytest.mark.parametrize(
    "text",
    [
        f"{MODEL_ID}/gguf/missing.gguf",  # not in the record
        "nobody/unknown/gguf/x.gguf",  # not an archived model
        "tiny-chat-Q4_K_M.gguf",  # not OWNER/REPO/PATH
    ],
)
def test_an_input_the_archive_does_not_record_is_exit_two(
    arch: Shelf, local: Path, text: str
) -> None:
    error = refused(arch.root, admit_request(arch, local, inputs=[text]))

    assert (only_problem(error, "--input", text).code, error.exit_code) == (2, 2)  # type: ignore[attr-defined]


def test_an_input_recorded_without_a_sha256_is_exit_two(arch: Shelf, local: Path) -> None:
    set_record_file(arch.root / "models" / MODEL_ID, Q4_REL, sha256=None)

    error = refused(arch.root, admit_request(arch, local))

    assert (only_problem(error, "--input", Q4_REL).code, error.exit_code) == (2, 2)  # type: ignore[attr-defined]


@pytest.mark.parametrize("damage", ["missing", "resized"])
def test_an_input_missing_or_resized_on_disk_is_exit_five(
    arch: Shelf, local: Path, damage: str
) -> None:
    if damage == "missing":
        archived(arch).unlink()
    else:
        archived(arch).write_bytes(b"truncated")

    error = refused(arch.root, admit_request(arch, local))

    assert (only_problem(error, "--input", Q4_REL).code, error.exit_code) == (5, 5)  # type: ignore[attr-defined]


def test_the_same_input_twice_is_refused(arch: Shelf, local: Path) -> None:
    error = refused(arch.root, admit_request(arch, local, inputs=[INPUT_ARG, INPUT_ARG]))

    assert (only_problem(error, "--input", INPUT_ARG).code, error.exit_code) == (2, 2)  # type: ignore[attr-defined]


def test_an_undeclared_tool_source_is_refused_with_sources_add_next(
    arch: Shelf, local: Path, tmp_path: Path
) -> None:
    stranger = make_upstream(tmp_path, owner="nobody", repo="undeclared")

    error = refused(
        arch.root, admit_request(arch, local, tool=f"{stranger.url}@{stranger.tip('main')}")
    )

    assert (only_problem(error, "--tool", stranger.url).code, error.exit_code) == (2, 2)  # type: ignore[attr-defined]
    assert any(argv[1:3] == ["sources", "add"] for argv in next_argv(error))


def test_an_unfetched_tool_commit_is_refused_with_sources_sync_next(
    arch: Shelf, local: Path
) -> None:
    unfetched = arch.engine.commit()

    error = refused(arch.root, admit_request(arch, local, tool=f"{arch.engine.url}@{unfetched}"))

    assert (only_problem(error, "--tool", unfetched).code, error.exit_code) == (2, 2)  # type: ignore[attr-defined]
    assert any(argv[1:3] == ["sources", "sync"] for argv in next_argv(error))


@pytest.mark.parametrize("shape", ["abbreviated", "no-sha"])
def test_a_tool_without_a_full_commit_is_refused(arch: Shelf, local: Path, shape: str) -> None:
    tool = (
        f"{arch.engine.url}@{arch.engine_sha[:12]}" if shape == "abbreviated" else arch.engine.url
    )

    error = refused(arch.root, admit_request(arch, local, tool=tool))

    assert (only_problem(error, "--tool").code, error.exit_code) == (2, 2)  # type: ignore[attr-defined]


def test_neither_command_nor_command_file_is_refused(arch: Shelf, local: Path) -> None:
    error = refused(arch.root, admit_request(arch, local, command=None))

    assert (only_problem(error, "--command").code, error.exit_code) == (2, 2)  # type: ignore[attr-defined]


def test_both_command_and_command_file_is_refused(arch: Shelf, local: Path, tmp_path: Path) -> None:
    command_file = tmp_path / "command.sh"
    command_file.write_text("./llama-quantize in out Q4_K_M\n", encoding="utf-8")

    error = refused(arch.root, admit_request(arch, local, command_file=command_file))

    assert (only_problem(error, "--command").code, error.exit_code) == (2, 2)  # type: ignore[attr-defined]


@pytest.mark.parametrize("problem", ["too-long-text", "too-long-file", "not-utf8", "missing"])
def test_a_command_over_one_mib_or_unreadable_is_refused(
    arch: Shelf, local: Path, tmp_path: Path, problem: str
) -> None:
    command_file = tmp_path / "command.sh"
    overrides: dict[str, object] = {"command": None, "command_file": command_file}
    if problem == "too-long-text":
        overrides = {"command": "x" * (MIB + 1)}
    elif problem == "too-long-file":
        command_file.write_bytes(b"x" * (MIB + 1))
    elif problem == "not-utf8":
        command_file.write_bytes(b"./llama-quantize \xff\xfe in out\n")

    error = refused(arch.root, admit_request(arch, local, **overrides))

    assert (only_problem(error, "--command").code, error.exit_code) == (2, 2)  # type: ignore[attr-defined]


def test_every_problem_is_listed_in_one_run_naming_its_flag_and_nothing_is_written(
    arch: Shelf, local: Path, tmp_path: Path
) -> None:
    archived(arch).write_bytes(b"truncated")
    stranger = make_upstream(tmp_path, owner="nobody", repo="undeclared")
    req = admit_request(
        arch,
        local,
        outputs=[f"{local}:exl3/model.safetensors"],
        tool=f"{stranger.url}@{stranger.tip('main')}",
        command=None,
    )
    models_before = tree_snapshot(arch.root / "models")
    marker_before = (arch.root / "archive.json").read_bytes()

    error = refused(arch.root, req)

    assert error.exit_code == 5  # type: ignore[attr-defined]
    problems = error.problems  # type: ignore[attr-defined]
    for flag in ("--output", "--input", "--tool", "--command"):
        assert any(flag in p.input for p in problems), f"{flag} missing from {problems}"
    for problem in problems:
        assert any(flag in problem.input for flag in FLAGS), problem
    assert sorted(p.code for p in problems) == [2, 2, 2, 5]
    assert tree_snapshot(arch.root / "models") == models_before
    assert (arch.root / "archive.json").read_bytes() == marker_before
    assert not (arch.root / ".staging" / "@acme").exists()
    assert not version_path(arch.root).exists()


def test_a_directory_that_is_not_an_archive_is_an_archive_fault(
    arch: Shelf, local: Path, tmp_path: Path
) -> None:
    from llm_preserver.sources.errors import SourceError

    plain = tmp_path / "plain"
    plain.mkdir()

    with pytest.raises(SourceError) as info:
        admit(plain, admit_request(arch, local))

    assert info.value.exit_code == 1
    assert list(plain.iterdir()) == []
