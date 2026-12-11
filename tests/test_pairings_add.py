"""``add_pairing``: record a pairing (spec 0033 criteria 1-4a, 6, 6a, 7).

API pinned here (``llm_preserver.pairings.add``, through
``pairing_shapes``): ``add_pairing(root, request, *, plan, policy,
on_event) -> PairResult``. ``PairResult`` has ``id`` (the directory
name, ``<YYYY-MM-DD>-<engine>[-N]``), ``model_id``, ``path`` (the
pairing directory, absolute), ``already_recorded``, ``plan``,
``complete`` (every pin closure followed), ``exit_code`` (0, or
``sources pin``'s partial code), ``next_steps`` (``NextCommand`` list),
and ``to_dict()`` (the envelope ``data``). The refusals live in
``test_pairings_checks.py``; file resolution in
``test_pairings_inputs.py``.

Expected red (test-first): ``llm_preserver.pairings`` does not exist
(ModuleNotFoundError naming the planned module).
"""

import os
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from git_shapes import gitmodules, make_upstream, refs_of
from local_derivative_shapes import EXL3, EXL3_REL, LOCAL_ID, standalone_derivative
from migrate_shapes import Q4_REL, sha256_hex, tree_snapshot
from pairing_shapes import (
    LAUNCH,
    MODEL_ID,
    Shelf,
    model_pairings,
    newer_readable_pairing,
    pair,
    read_pairing,
    request,
    shelf,
)
from sources_shapes import add_upstream, is_iso_utc, pin_ref, source_dir


@pytest.fixture
def arch(tmp_path: Path) -> Shelf:
    return shelf(tmp_path)


def test_a_pairing_is_filed_by_model_utc_date_and_engine_repo_name(arch: Shelf) -> None:
    before = datetime.now(UTC)
    result = pair(arch.root, request(arch))
    after = datetime.now(UTC)

    (directory,) = model_pairings(arch.root)
    stored = read_pairing(directory)
    created = datetime.fromisoformat(stored["created_at"])
    assert is_iso_utc(stored["created_at"])
    assert before - timedelta(seconds=1) <= created <= after
    assert directory.name == f"{created.date().isoformat()}-llama.cpp"
    assert directory.parent == arch.root / "pairings" / "acme" / "tiny-chat"
    assert (result.id, result.model_id) == (directory.name, MODEL_ID)  # type: ignore[attr-defined]
    assert Path(result.path).resolve() == directory.resolve()  # type: ignore[attr-defined]
    assert (result.already_recorded, result.plan, result.exit_code) == (False, False, 0)  # type: ignore[attr-defined]
    assert (stored["schema_version"], stored["id"], stored["model_id"]) == (
        1,
        directory.name,
        MODEL_ID,
    )
    assert (directory / "PAIRING.md").is_file()


def test_pairing_json_holds_the_engine_and_dependency_as_commit_references(arch: Shelf) -> None:
    from llm_preserver.sources.models import SOURCES_SCHEMA_VERSION

    pair(
        arch.root,
        request(arch, commit=arch.engine_sha.upper(), depends=[f"{arch.dep.url}@{arch.dep_sha}"]),
    )

    stored = read_pairing(model_pairings(arch.root)[0])
    assert stored["engine"] == {
        "ref_version": 1,
        "kind": "commit",
        "target": arch.engine.url,
        "pin": arch.engine_sha,
        "target_schema_version": SOURCES_SCHEMA_VERSION,
    }
    assert [(d["kind"], d["target"], d["pin"]) for d in stored["depends"]] == [
        ("commit", arch.dep.url, arch.dep_sha)
    ]
    (primary,) = stored["files"]
    assert primary["ref"]["pin"] == sha256_hex(
        (arch.root / "models" / MODEL_ID / Q4_REL).read_bytes()
    )


def test_the_engine_and_every_dependency_are_pinned(arch: Shelf) -> None:
    pair(arch.root, request(arch, depends=[f"{arch.dep.url}@{arch.dep_sha}"]))

    assert refs_of(source_dir(arch.root, arch.engine))[pin_ref(arch.engine_sha)] == arch.engine_sha
    assert refs_of(source_dir(arch.root, arch.dep))[pin_ref(arch.dep_sha)] == arch.dep_sha


def test_different_content_the_same_day_gets_the_next_number(arch: Shelf) -> None:
    first = pair(arch.root, request(arch))
    second = pair(arch.root, request(arch, note="second route, other host"))
    third = pair(arch.root, request(arch, launch=LAUNCH + " --flash-attn"))

    if len({r.id[:10] for r in (first, second, third)}) != 1:  # type: ignore[attr-defined]
        pytest.skip("the run crossed UTC midnight")
    assert [second.id, third.id] == [f"{first.id}-2", f"{first.id}-3"]  # type: ignore[attr-defined]
    assert [p.name for p in model_pairings(arch.root)] == sorted(
        [first.id, second.id, third.id]  # type: ignore[attr-defined]
    )


def test_an_identical_re_run_returns_the_existing_pairing_and_writes_nothing(
    arch: Shelf,
) -> None:
    req = request(arch, note="2x 24GB GPUs", depends=[f"{arch.dep.url}@{arch.dep_sha}"])
    first = pair(arch.root, req)
    before = tree_snapshot(arch.root / "pairings")

    again = pair(
        arch.root,
        request(
            arch,
            commit=arch.engine_sha.upper(),
            note="2x 24GB GPUs",
            depends=[f"{arch.dep.url}@{arch.dep_sha}"],
        ),
    )

    assert (again.already_recorded, again.id, again.exit_code) == (True, first.id, 0)  # type: ignore[attr-defined]
    assert again.to_dict()["already_recorded"] is True  # type: ignore[attr-defined]
    assert tree_snapshot(arch.root / "pairings") == before


def test_plan_writes_nothing_anywhere_in_the_archive(arch: Shelf) -> None:
    before = tree_snapshot(arch.root)

    result = pair(arch.root, request(arch, depends=[f"{arch.dep.url}@{arch.dep_sha}"]), plan=True)

    assert (result.plan, result.exit_code, result.already_recorded) == (True, 0, False)  # type: ignore[attr-defined]
    assert not Path(result.path).exists()  # type: ignore[attr-defined]
    assert tree_snapshot(arch.root) == before


def test_a_partial_pin_closure_still_writes_and_exits_with_pins_partial_code(
    arch: Shelf, tmp_path: Path
) -> None:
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

    (directory,) = model_pairings(arch.root)
    assert directory.name.endswith("-exllamav3")
    assert read_pairing(directory)["engine"]["pin"] == sha
    assert (result.complete, result.exit_code) == (False, 4)  # type: ignore[attr-defined]
    assert any(
        step.argv[1:3] == ["sources", "pin"]
        for step in result.next_steps  # type: ignore[attr-defined]
    )


@pytest.mark.parametrize(
    ("content", "stored"),
    [
        (b'./run --tpl "{{ x }}" $HOME\n', './run --tpl "{{ x }}" $HOME'),
        (b"./run \\\n  --a 1\n\n", "./run \\\n  --a 1\n"),  # only one newline dropped
        (b"./run --no-newline", "./run --no-newline"),
    ],
)
def test_launch_file_is_stored_verbatim_minus_one_trailing_newline(
    arch: Shelf, tmp_path: Path, content: bytes, stored: str
) -> None:
    launch_file = tmp_path / "launch.sh"
    launch_file.write_bytes(content)

    pair(arch.root, request(arch, launch=None, launch_file=launch_file))

    assert read_pairing(model_pairings(arch.root)[0])["launch"] == stored


def test_launch_and_note_are_stored_verbatim(arch: Shelf) -> None:
    note = "2x 24GB GPUs, driver 5xx, helper module loaded\n  image: ghcr.io/x:1  "
    pair(arch.root, request(arch, note=note))

    stored = read_pairing(model_pairings(arch.root)[0])
    assert (stored["launch"], stored["note"]) == (LAUNCH, note)


def test_a_local_derivative_can_be_paired(arch: Shelf) -> None:
    standalone_derivative(arch.root)

    result = pair(arch.root, request(arch, model_id=LOCAL_ID, files=[f"{EXL3_REL}:primary"]))

    (directory,) = model_pairings(arch.root, LOCAL_ID)
    assert result.exit_code == 0  # type: ignore[attr-defined]
    (primary,) = read_pairing(directory)["files"]
    assert primary["ref"] == {
        "ref_version": 1,
        "kind": "model-file",
        "target": f"{LOCAL_ID}/{EXL3_REL}",
        "pin": sha256_hex(EXL3),
        "target_schema_version": primary["ref"]["target_schema_version"],
    }
    assert isinstance(primary["ref"]["target_schema_version"], int)


def test_a_failed_write_leaves_no_partial_pairing_directory(
    arch: Shelf, monkeypatch: pytest.MonkeyPatch
) -> None:
    from llm_preserver.sources.errors import SourceError

    home = arch.root / "pairings"
    real_rename, real_replace = os.rename, os.replace

    def failing(real):  # type: ignore[no-untyped-def]
        def move(src, dst, *args, **kwargs):  # type: ignore[no-untyped-def]
            if Path(src).absolute().is_relative_to(home.absolute()):
                raise OSError(5, "simulated I/O error", str(src))
            return real(src, dst, *args, **kwargs)

        return move

    monkeypatch.setattr(os, "rename", failing(real_rename))
    monkeypatch.setattr(os, "replace", failing(real_replace))

    with pytest.raises((OSError, SourceError)):
        pair(arch.root, request(arch))

    assert model_pairings(arch.root) == []


def test_a_name_taken_between_choosing_and_renaming_moves_to_the_next_number(
    arch: Shelf, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Another writer took the chosen name after it was picked: the rename
    # must move on to -2 and leave no temporary directory behind.
    from llm_preserver.pairings import store

    pair(arch.root, request(arch))
    (first,) = model_pairings(arch.root)
    real = store.taken_names
    calls: list[int] = []

    def stale_once(home: Path) -> set[str]:
        calls.append(1)
        return set() if len(calls) == 1 else real(home)

    monkeypatch.setattr(store, "taken_names", stale_once)

    result = pair(arch.root, request(arch, note="different"))

    assert Path(result.path).name == f"{first.name}-2"  # type: ignore[attr-defined]
    assert sorted(p.name for p in model_pairings(arch.root)) == [first.name, f"{first.name}-2"]


def test_a_pairing_a_newer_tool_wrote_is_never_matched_as_already_recorded(
    arch: Shelf,
) -> None:
    """It may differ in fields this tool cannot see (spec 0034 review decision)."""
    import json

    req = request(arch, note="2x 24GB GPUs")
    first = pair(arch.root, req)
    stored = model_pairings(arch.root)[0] / "pairing.json"
    rewritten = newer_readable_pairing(read_pairing(model_pairings(arch.root)[0]))
    stored.write_text(json.dumps(rewritten), encoding="utf-8")

    again = pair(arch.root, request(arch, note="2x 24GB GPUs"))

    assert again.already_recorded is False  # type: ignore[attr-defined]
    assert again.id != first.id  # type: ignore[attr-defined]
    assert len(model_pairings(arch.root)) == 2
