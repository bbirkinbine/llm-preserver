"""``verify --json``: scope, ``--staging``, stops, interrupts and progress (spec 0041 criterion 12).

Companion to ``test_cli_verify_json.py``, which names the contract.

Expected red (test-first): ``verify`` refuses ``--json``.
"""

from collections.abc import Callable
from pathlib import Path

import pytest
from json_read_shapes import (
    events_named,
    make_unwalkable,
    next_argvs,
    read_json,
    refused,
    run_json,
)
from migrate_shapes import Q4, Q4_REL, Q8, Q8_REL, build_directory, init_archive_dir

FIRST, SECOND = "acme/tiny-chat", "beta/coder"
PAYLOADS = {Q4_REL: Q4, Q8_REL: Q8}
PART = b"half a download"
NO_SECTIONS = {"produced": None, "engine_sources": None, "pairings": None}


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Two intact models and nothing else."""
    monkeypatch.delenv("LLM_PRESERVER_ARCHIVE", raising=False)
    archive = init_archive_dir(tmp_path)
    for model_id in (FIRST, SECOND):
        build_directory(archive, model_id, [("gguf", model_id, PAYLOADS)])
    return archive


def leave_download(root: Path, model_id: str) -> dict:
    """Two partial files under ``.staging/``; the entry ``verify`` gives for them."""
    leaf = root / ".staging" / model_id
    leaf.mkdir(parents=True)
    for name in ("a.incomplete", "b.incomplete"):
        (leaf / name).write_bytes(PART)
    return {
        "model_id": model_id,
        "path": str(leaf),
        "total_bytes": 2 * len(PART),
        "file_count": 2,
    }


def model_ids(data: dict) -> list[str]:
    return [model["model_id"] for model in data["models"]]


# --- Scope and stops. ---


def test_an_empty_archive_has_no_models_and_no_sections(tmp_path: Path) -> None:
    data = read_json("verify", str(init_archive_dir(tmp_path)))["data"]

    assert (data["models"], data["abandoned_downloads"], data["finished"]) == ([], [], True)
    assert {key: data[key] for key in NO_SECTIONS} == NO_SECTIONS


def test_repo_audits_that_model_only(root: Path) -> None:
    (root / "models" / FIRST / Q4_REL).unlink()  # the other model's damage is out of scope

    data = read_json("verify", str(root), "--repo", SECOND)["data"]

    assert (data["repo"], model_ids(data)) == (SECOND, [SECOND])


def test_the_model_alias_scopes_and_leaves_a_note_event(root: Path) -> None:
    envelope, events = run_json("verify", str(root), "--model", SECOND)

    assert envelope["data"]["repo"] == SECOND
    (note,) = events_named(events, "note")
    assert "--repo" in note["message"]


def test_an_unknown_repo_carries_the_ids_that_exist(root: Path) -> None:
    envelope, events = run_json("verify", str(root), "--repo", "nobody/nothing", code=2)

    assert "nobody/nothing" in envelope["message"]
    assert envelope["data"] == {"known_ids": [FIRST, SECOND]}
    assert events == []


@pytest.mark.parametrize(
    ("argv", "code"),
    [
        (["--repo", FIRST, "--model", FIRST], 2),
        (["--repo", "not-an-id"], 1),
        (["--staging", "--repo", "not-an-id"], 1),
        (["--repo", "@no-name"], 1),
    ],
    ids=["both-spellings", "malformed", "malformed-staging", "malformed-produced"],
)
def test_bad_scope_arguments_stop_as_an_envelope(root: Path, argv: list[str], code: int) -> None:
    assert refused("verify", str(root), *argv, code=code)["next"] == []


@pytest.mark.parametrize("argv", [[], ["--staging"]], ids=["audit", "staging"])
def test_a_directory_that_is_not_an_archive_is_refused_as_an_envelope(
    tmp_path: Path, argv: list[str]
) -> None:
    assert refused("verify", str(tmp_path), *argv)["next"] == []


# --- Abandoned downloads. ---


def test_staging_reports_only_the_abandoned_downloads(root: Path) -> None:
    left = [leave_download(root, "acme/half"), leave_download(root, "zeta/half")]

    envelope, events = run_json("verify", str(root), "--staging")

    assert envelope["data"] == {
        "archive": str(root),
        "mode": "staging",
        "repo": None,
        "finished": True,
        "manifests_not_rewritten": False,
        "models": None,
        **NO_SECTIONS,
        "abandoned_downloads": left,
        "notes": [],
    }
    assert envelope["next"] == []
    assert events == []


def test_staging_with_nothing_left_is_an_empty_list(root: Path) -> None:
    assert read_json("verify", str(root), "--staging")["data"]["abandoned_downloads"] == []


def test_staging_scoped_to_one_id_or_naming_those_present(root: Path) -> None:
    leave_download(root, "acme/half")
    wanted = leave_download(root, "zeta/half")

    scoped = read_json("verify", str(root), "--staging", "--repo", "zeta/half")["data"]
    unknown = read_json("verify", str(root), "--staging", "--repo", FIRST, code=2)["data"]

    assert (scoped["repo"], scoped["abandoned_downloads"]) == ("zeta/half", [wanted])
    assert unknown == {"known_ids": ["acme/half", "zeta/half"]}


def test_an_audit_lists_abandoned_downloads_with_the_command_that_shows_them(root: Path) -> None:
    left = leave_download(root, SECOND)

    whole = read_json("verify", str(root))
    other = read_json("verify", str(root), "--repo", FIRST)

    assert whole["data"]["abandoned_downloads"] == [left]
    assert next_argvs(whole) == [["llm-preserver", "verify", str(root), "--staging"]]
    assert (other["data"]["abandoned_downloads"], other["next"]) == ([], [])


def test_an_unreadable_staging_is_null_in_an_audit_and_a_stop_under_staging(root: Path) -> None:
    make_unwalkable(root / ".staging")

    assert read_json("verify", str(root))["data"]["abandoned_downloads"] is None
    assert ".staging" in refused("verify", str(root), "--staging")["message"]


def test_paths_are_absolute_for_a_relative_archive(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    left = leave_download(root, SECOND)
    monkeypatch.chdir(root.parent)

    envelope = read_json("verify", root.name)

    data = envelope["data"]
    assert Path(data["archive"]).is_absolute()
    assert data["models"][0]["path"] == str(root / "models" / FIRST)
    assert data["abandoned_downloads"] == [left]
    assert next_argvs(envelope) == [["llm-preserver", "verify", str(root), "--staging"]]


# --- Interrupts and progress. ---


def test_an_interrupted_audit_keeps_the_models_it_finished(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from llm_preserver import hashing

    real = hashing.sha256_of

    def interrupted(path: Path, progress: Callable[[int], None] | None = None) -> str:
        if SECOND in Path(path).as_posix():
            raise KeyboardInterrupt
        return real(path, progress)

    monkeypatch.setattr(hashing, "sha256_of", interrupted)

    data = read_json("verify", str(root), code=130)["data"]

    assert data["finished"] is False
    assert [(model["model_id"], model["integrity"]) for model in data["models"]] == [
        (FIRST, "valid")
    ]


def test_an_interrupted_staging_scan_is_one_unfinished_envelope(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    leave_download(root, SECOND)

    def interrupted(leaf: Path) -> tuple[int, int]:
        raise KeyboardInterrupt

    monkeypatch.setattr("llm_preserver.model_scan._leaf_size_and_count", interrupted)

    data = read_json("verify", str(root), "--staging", code=130)["data"]

    assert (data["mode"], data["finished"]) == ("staging", False)


def test_progress_is_an_event_per_model_then_one_per_hashed_file(root: Path) -> None:
    _, events = run_json("verify", str(root), "--repo", FIRST)

    assert events == [
        {
            "event": "model-start",
            "model_id": FIRST,
            "file_count": 2,
            "recorded_bytes": len(Q4) + len(Q8),
        },
        {"event": "file-start", "path": Q4_REL, "size_bytes": len(Q4)},
        {"event": "file-start", "path": Q8_REL, "size_bytes": len(Q8)},
    ]


def test_a_quick_run_announces_models_and_hashes_no_file(root: Path) -> None:
    _, events = run_json("verify", str(root), "--quick")

    assert [(event["event"], event["model_id"]) for event in events] == [
        ("model-start", FIRST),
        ("model-start", SECOND),
    ]
