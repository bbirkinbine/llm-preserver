"""The pairings half of ``verify`` (spec 0033 criteria 8, 10).

For every pairing: ``pairing.json`` parses (a newer ``schema_version``
is reported as newer, not as a problem); each pinned commit still
resolves in ``sources/``; each referenced model file still exists in
its model's record with the same SHA-256. A ``tests/`` subdirectory of
``pair test`` results (spec 0035) inside a pairing directory is
ignored: verify never reads results. A pairing whose pin closure is
incomplete is marked, not failed. Read-only.

API pinned here (planned ``llm_preserver.verify.pairings``):
``verify_pairings(root) -> report``; ``report.pairings`` holds one
check per pairing directory with ``model_id``, ``id``, ``problems``
(text naming what failed; empty when intact), ``newer``, and
``closure_incomplete``. Exit codes, ``--quick`` and ``--repo`` are CLI
rules, pinned in ``test_cli_verify_pairings.py``.

Expected red (test-first): ``llm_preserver.verify.pairings`` does not
exist (ModuleNotFoundError naming the planned module).
"""

import json
import shutil
from collections.abc import Callable
from pathlib import Path

import pytest
from git_shapes import gitmodules, make_upstream
from migrate_shapes import Q4, Q4_REL, sha256_hex
from pairing_shapes import (
    COMPANION_ARG,
    COMPANION_ID,
    MODEL_ID,
    Shelf,
    pair,
    read_pairing,
    request,
    set_record_file,
    shelf,
    supersede,
    write_pairing,
)
from sources_shapes import add_upstream, source_dir


@pytest.fixture
def arch(tmp_path: Path) -> Shelf:
    return shelf(tmp_path)


def checks(root: Path) -> dict[str, object]:
    """Each pairing's check, by pairing id."""
    from llm_preserver.verify.pairings import verify_pairings

    return {check.id: check for check in verify_pairings(root).pairings}


def paired(arch: Shelf) -> object:
    """A pairing of Q4 (primary) and the companion's Q6 (draft), with the dependency."""
    return pair(
        arch.root,
        request(
            arch,
            files=[f"{Q4_REL}:primary", f"{COMPANION_ARG}:draft"],
            depends=[f"{arch.dep.url}@{arch.dep_sha}"],
        ),
    )


@pytest.mark.parametrize("with_tests_dir", [False, True], ids=["plain", "with-tests-subdir"])
def test_an_intact_pairing_has_no_problems(arch: Shelf, with_tests_dir: bool) -> None:
    result = paired(arch)
    if with_tests_dir:
        tests_dir = Path(result.path) / "tests"  # type: ignore[attr-defined]
        tests_dir.mkdir()
        (tests_dir / "run.json").write_text("{not a pairing", encoding="utf-8")

    found = checks(arch.root)

    check = found[result.id]  # type: ignore[attr-defined]
    assert set(found) == {result.id}  # type: ignore[attr-defined]
    assert (check.model_id, check.problems, check.newer) == (MODEL_ID, [], False)  # type: ignore[attr-defined]
    assert check.closure_incomplete is False  # type: ignore[attr-defined]


def test_a_pairing_json_that_does_not_parse_is_a_problem_and_others_are_still_checked(
    arch: Shelf,
) -> None:
    good = paired(arch)
    bad = arch.root / "pairings" / MODEL_ID / "2026-01-05-llama.cpp"
    bad.mkdir()
    (bad / "pairing.json").write_text("{not json", encoding="utf-8")

    found = checks(arch.root)

    assert found[bad.name].problems  # type: ignore[attr-defined]
    assert found[good.id].problems == []  # type: ignore[attr-defined]


def test_a_newer_pairing_json_is_reported_as_newer_not_as_a_problem(arch: Shelf) -> None:
    result = paired(arch)
    newer = Path(result.path).parent / "2026-01-05-llama.cpp"  # type: ignore[attr-defined]
    stored = read_pairing(Path(result.path))  # type: ignore[attr-defined]
    write_pairing(newer, {**stored, "schema_version": 3, "id": newer.name, "added_in_v3": True})

    check = checks(arch.root)[newer.name]

    assert (check.newer, check.problems) == (True, [])  # type: ignore[attr-defined]


@pytest.mark.parametrize("which", ["engine", "dependency"])
def test_a_pinned_commit_that_no_longer_resolves_is_a_problem_naming_it(
    arch: Shelf, which: str
) -> None:
    result = paired(arch)
    upstream, sha = (
        (arch.engine, arch.engine_sha) if which == "engine" else (arch.dep, arch.dep_sha)
    )
    shutil.rmtree(source_dir(arch.root, upstream))

    problems = checks(arch.root)[result.id].problems  # type: ignore[attr-defined]

    assert len(problems) == 1, problems
    assert sha in problems[0].text


def _drop_entry(arch: Shelf) -> str:
    path = arch.root / "models" / MODEL_ID / "model-record.json"
    record = json.loads(path.read_text(encoding="utf-8"))
    for artifact in record["artifacts"]:
        artifact["files"] = [e for e in artifact["files"] if e["path"] != Q4_REL]
    path.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    return f"{MODEL_ID}/{Q4_REL}"


def _change_sha(arch: Shelf) -> str:
    set_record_file(arch.root / "models" / MODEL_ID, Q4_REL, sha256="0" * 64)
    return f"{MODEL_ID}/{Q4_REL}"


def _replace(arch: Shelf) -> str:
    # pull --replace, then the superseded copy (the pinned SHA) is gone
    # from the record: no archived copy holds the paired bytes. (With
    # the copy still recorded and on disk the pairing is intact, decision
    # (2), pinned below.)
    dated = supersede(arch.root, MODEL_ID, Q4_REL, b"q4 weight bytes, requantized")
    path = arch.root / "models" / MODEL_ID / "model-record.json"
    record = json.loads(path.read_text(encoding="utf-8"))
    for artifact in record["artifacts"]:
        artifact["files"] = [e for e in artifact["files"] if e["path"] != dated]
    path.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    return f"{MODEL_ID}/{Q4_REL}"


def _companion_gone(arch: Shelf) -> str:
    shutil.rmtree(arch.root / "models" / COMPANION_ID)
    return COMPANION_ARG


@pytest.mark.parametrize(
    "damage",
    [_drop_entry, _change_sha, _replace, _companion_gone],
    ids=["entry-dropped", "record-sha-changed", "replaced-copy-unrecorded", "companion-model-gone"],
)
def test_a_model_file_missing_from_its_record_or_with_another_sha_is_a_problem(
    arch: Shelf, damage: Callable[[Shelf], str]
) -> None:
    result = paired(arch)
    target = damage(arch)

    problems = checks(arch.root)[result.id].problems  # type: ignore[attr-defined]

    assert len(problems) == 1, problems
    assert target in problems[0].text


def test_an_incomplete_closure_is_marked_but_is_not_a_problem(arch: Shelf, tmp_path: Path) -> None:
    engine = make_upstream(tmp_path, owner="turboderp-org", repo="exllamav3", with_history=False)
    sha = engine.commit(
        files={
            "README.md": b"engine\n",
            ".gitmodules": gitmodules({"legacy": "http://example.test/acme/legacy"}),
        },
        gitlinks={"legacy": "cd" * 20},
    )
    add_upstream(arch.root, engine.url)
    result = pair(arch.root, request(arch, engine=engine.url, commit=sha))

    check = checks(arch.root)[result.id]  # type: ignore[attr-defined]

    assert (check.closure_incomplete, check.problems) == (True, [])  # type: ignore[attr-defined]


# --- Pass 3a review (spec 0033 Standing decisions; criterion 10). ---


def test_a_record_sha256_in_upper_case_still_matches_the_lowercase_pin(arch: Shelf) -> None:
    result = paired(arch)
    set_record_file(arch.root / "models" / MODEL_ID, Q4_REL, sha256=sha256_hex(Q4).upper())

    check = checks(arch.root)[result.id]  # type: ignore[attr-defined]

    assert check.problems == []  # type: ignore[attr-defined]


def _deleted(file: Path) -> None:
    file.unlink()


def _resized(file: Path) -> None:
    file.write_bytes(file.read_bytes() + b"tail")


def _symlinked(file: Path) -> None:
    # Same bytes and size behind the link: only an lstat sees the change.
    twin = file.with_name(file.name + ".twin")
    twin.write_bytes(file.read_bytes())
    file.unlink()
    file.symlink_to(twin)


@pytest.mark.parametrize(
    "damage", [_deleted, _resized, _symlinked], ids=["deleted", "resized", "symlink"]
)
def test_a_referenced_file_not_on_disk_with_its_recorded_size_is_a_problem(
    arch: Shelf, damage: Callable[[Path], None]
) -> None:
    result = paired(arch)
    damage(arch.root / "models" / MODEL_ID / Q4_REL)

    problems = checks(arch.root)[result.id].problems  # type: ignore[attr-defined]

    assert len(problems) == 1, problems
    assert f"{MODEL_ID}/{Q4_REL}" in problems[0].text


def test_after_a_replace_the_superseded_copy_keeps_the_pairing_intact_and_is_named(
    arch: Shelf,
) -> None:
    result = paired(arch)
    dated = supersede(arch.root, MODEL_ID, Q4_REL, b"q4 weight bytes, requantized")

    check = checks(arch.root)[result.id]  # type: ignore[attr-defined]

    assert check.problems == []  # type: ignore[attr-defined]
    assert len(check.notes) == 1, check.notes  # type: ignore[attr-defined]
    assert dated in check.notes[0]  # type: ignore[attr-defined]


def test_after_a_replace_a_superseded_copy_missing_from_disk_is_a_problem(arch: Shelf) -> None:
    result = paired(arch)
    dated = supersede(arch.root, MODEL_ID, Q4_REL, b"q4 weight bytes, requantized")
    (arch.root / "models" / MODEL_ID / dated).unlink()

    problems = checks(arch.root)[result.id].problems  # type: ignore[attr-defined]

    assert len(problems) == 1, problems
    assert f"{MODEL_ID}/{Q4_REL}" in problems[0].text
