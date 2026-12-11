"""``add_pairing`` refusals: checked before stored, all at once (spec 0033 2, 3, 6).

A refused ``add_pairing`` raises
``llm_preserver.pairings.checks.PairingRefusedError`` (a
``SourceError``) whose ``problems`` list every problem found in the run,
each a ``Problem(code, input, detail)``: ``input`` names the argument
(the path, URL or SHA), ``code`` is 2 for input problems and 5 for an
archived file whose size disagrees with its record. The error's
``exit_code`` is 5 when any problem is 5, else 2 (plan read-back), and
its ``next_steps`` carry the recovery commands (``sources add`` for an
undeclared URL, ``sources sync`` for an unfetched commit). Nothing is
written on a refusal, and ``--plan`` runs the same checks.

Expected red (test-first): ``llm_preserver.pairings`` does not exist
(ModuleNotFoundError naming the planned module).
"""

from pathlib import Path

import pytest
from git_shapes import make_upstream, refs_of
from migrate_shapes import Q4_REL, tree_snapshot
from pairing_shapes import (
    MMPROJ_REL,
    MODEL_ID,
    Shelf,
    pair,
    problem_inputs,
    refused,
    request,
    set_record_file,
    shelf,
)
from sources_shapes import source_dir


@pytest.fixture
def arch(tmp_path: Path) -> Shelf:
    return shelf(tmp_path)


def model_file(arch: Shelf, rel: str) -> Path:
    return arch.root / "models" / MODEL_ID / rel


def next_argv(error: object) -> list[list[str]]:
    return [list(step.argv) for step in error.next_steps]  # type: ignore[attr-defined]


def test_a_file_the_record_does_not_hold_is_refused_naming_it(arch: Shelf) -> None:
    error = refused(arch.root, request(arch, files=["gguf/missing.gguf:primary"]))

    (problem,) = error.problems  # type: ignore[attr-defined]
    assert (problem.code, error.exit_code) == (2, 2)  # type: ignore[attr-defined]
    assert "gguf/missing.gguf" in problem.input
    assert problem.detail
    assert not (arch.root / "pairings").exists()


def test_a_file_whose_record_holds_no_sha256_is_refused(arch: Shelf) -> None:
    set_record_file(arch.root / "models" / MODEL_ID, MMPROJ_REL, sha256=None)

    error = refused(
        arch.root, request(arch, files=[f"{Q4_REL}:primary", f"{MMPROJ_REL}:projector"])
    )

    assert error.exit_code == 2  # type: ignore[attr-defined]
    (only,) = problem_inputs(error)
    assert MMPROJ_REL in only
    assert not (arch.root / "pairings").exists()


def test_a_size_that_disagrees_with_the_record_exits_five(arch: Shelf) -> None:
    model_file(arch, Q4_REL).write_bytes(b"truncated")

    error = refused(arch.root, request(arch))

    (problem,) = error.problems  # type: ignore[attr-defined]
    assert (problem.code, error.exit_code) == (5, 5)  # type: ignore[attr-defined]
    assert Q4_REL in problem.input
    assert not (arch.root / "pairings").exists()


def test_every_problem_is_reported_in_one_run_and_five_wins_over_two(
    arch: Shelf, tmp_path: Path
) -> None:
    model_file(arch, Q4_REL).write_bytes(b"truncated")
    stranger = make_upstream(tmp_path, owner="nobody", repo="undeclared")
    req = request(
        arch,
        commit=arch.engine_sha[:12],
        files=[f"{Q4_REL}:primary", "gguf/missing.gguf:other"],
        depends=[f"{stranger.url}@{stranger.tip('main')}"],
    )

    error = refused(arch.root, req)

    assert error.exit_code == 5  # type: ignore[attr-defined]
    inputs = " | ".join(problem_inputs(error))
    for named in (Q4_REL, "gguf/missing.gguf", arch.engine_sha[:12], stranger.url):
        assert named in inputs, f"{named} missing from {inputs}"
    codes = sorted(problem.code for problem in error.problems)  # type: ignore[attr-defined]
    assert codes == [2, 2, 2, 5]


@pytest.mark.parametrize("slot", ["engine", "depends"])
def test_an_undeclared_source_is_refused_with_sources_add_next(
    arch: Shelf, tmp_path: Path, slot: str
) -> None:
    stranger = make_upstream(tmp_path, owner="nobody", repo="undeclared")
    sha = stranger.tip("main")
    assert sha is not None
    if slot == "engine":
        req = request(arch, engine=stranger.url, commit=sha)
    else:
        req = request(arch, depends=[f"{stranger.url}@{sha}"])

    error = refused(arch.root, req)

    assert error.exit_code == 2  # type: ignore[attr-defined]
    assert any(stranger.url in text for text in problem_inputs(error))
    assert any(
        argv[1:3] == ["sources", "add"] and stranger.url in argv for argv in next_argv(error)
    )
    assert not (arch.root / "pairings").exists()


@pytest.mark.parametrize("slot", ["engine", "depends"])
def test_an_unfetched_commit_is_refused_with_sources_sync_next(arch: Shelf, slot: str) -> None:
    upstream = arch.engine if slot == "engine" else arch.dep
    unfetched = upstream.commit()
    if slot == "engine":
        req = request(arch, commit=unfetched)
    else:
        req = request(arch, depends=[f"{arch.dep.url}@{unfetched}"])

    error = refused(arch.root, req)

    assert error.exit_code == 2  # type: ignore[attr-defined]
    assert any(unfetched in text for text in problem_inputs(error))
    assert any(argv[1:3] == ["sources", "sync"] for argv in next_argv(error))


@pytest.mark.parametrize("slot", ["engine", "depends"])
def test_an_abbreviated_sha_is_refused_and_nothing_is_pinned(arch: Shelf, slot: str) -> None:
    if slot == "engine":
        req = request(arch, commit=arch.engine_sha[:12])
    else:
        req = request(arch, depends=[f"{arch.dep.url}@{arch.dep_sha[:12]}"])

    error = refused(arch.root, req)

    assert error.exit_code == 2  # type: ignore[attr-defined]
    for upstream in (arch.engine, arch.dep):
        pins = [ref for ref in refs_of(source_dir(arch.root, upstream)) if "llm-preserver" in ref]
        assert pins == []
    assert not (arch.root / "pairings").exists()


def test_launch_and_launch_file_together_are_refused(arch: Shelf, tmp_path: Path) -> None:
    launch_file = tmp_path / "launch.sh"
    launch_file.write_text("./run\n", encoding="utf-8")

    error = refused(arch.root, request(arch, launch_file=launch_file))

    assert error.exit_code == 2  # type: ignore[attr-defined]
    assert not (arch.root / "pairings").exists()


def test_plan_runs_every_check(arch: Shelf) -> None:
    model_file(arch, Q4_REL).write_bytes(b"truncated")
    before = tree_snapshot(arch.root)

    error = refused(arch.root, request(arch, commit=arch.engine_sha[:12]), plan=True)

    assert error.exit_code == 5  # type: ignore[attr-defined]
    assert len(error.problems) == 2  # type: ignore[attr-defined]
    assert tree_snapshot(arch.root) == before


def test_a_refusal_after_a_good_run_leaves_the_earlier_pairing_alone(arch: Shelf) -> None:
    pair(arch.root, request(arch))
    before = tree_snapshot(arch.root / "pairings")
    model_file(arch, Q4_REL).write_bytes(b"truncated")

    refused(arch.root, request(arch, note="a different route"))

    assert tree_snapshot(arch.root / "pairings") == before
