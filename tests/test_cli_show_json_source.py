"""``show URL --json`` (spec 0041 criterion 12, ``kind: "source"``).

Companion to ``test_cli_show_json.py``, which names the contract. The
``file://`` upstreams need ``llm_preserver.cli.sources_cmd.URL_POLICY``
patched, as in ``test_cli_show_pairings.py``.

Expected red (test-first): ``show`` refuses ``--json``.
"""

import shutil
from pathlib import Path

import pytest
from git_shapes import Upstream
from json_read_shapes import (
    drop_pins,
    invoke,
    make_unwalkable,
    next_argvs,
    read_json,
    refused,
)
from pairing_shapes import MODEL_ID, Shelf, pair, request, shelf
from sources_shapes import (
    USERINFO_LEAKS,
    file_policy,
    is_iso_utc,
    plant_sync_failure,
    source_dir,
    sources_json,
)

SOURCE_KEYS = {
    "kind",
    "archive",
    "url",
    "path",
    "missing",
    "size_bytes",
    "size_error",
    "added_at",
    "last_synced_at",
    "last_sync_failure",
    "pins",
    "unpinned_commits",
    "notes",
}
PIN_KEYS = {"sha", "pinned_at", "submodules", "unresolved", "pairings"}
FAILED = "2026-12-01T12:00:00Z"
UNDECLARED = "https://github.com/acme/never-declared"


@pytest.fixture
def arch(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Shelf:
    """Two sources: the engine of one pairing, and that pairing's dependency."""
    monkeypatch.delenv("LLM_PRESERVER_ARCHIVE", raising=False)
    monkeypatch.setattr("llm_preserver.cli.sources_cmd.URL_POLICY", file_policy())
    built = shelf(tmp_path)
    pair(built.root, request(built, depends=[f"{built.dep.url}@{built.dep_sha}"]))
    return built


def show(arch: Shelf, upstream: Upstream) -> dict:
    data: dict = read_json("show", upstream.url, str(arch.root))["data"]
    assert set(data) == SOURCE_KEYS
    assert (data["kind"], data["url"]) == ("source", upstream.url)
    return data


def use_of(arch: Shelf, role: str, *, closure_incomplete: bool = False) -> dict:
    """The one pairing of the archive, as a source names it."""
    (directory,) = (arch.root / "pairings" / MODEL_ID).iterdir()
    return {
        "model_id": MODEL_ID,
        "id": directory.name,
        "role": role,
        "state": "recorded",
        "closure_incomplete": closure_incomplete,
    }


def test_an_engine_lists_its_pin_and_the_pairing_using_it(arch: Shelf) -> None:
    (stored,) = [s for s in sources_json(arch.root)["sources"] if s["url"] == arch.engine.url]  # type: ignore[attr-defined]

    data = show(arch, arch.engine)

    assert data["archive"] == str(arch.root)
    assert data["path"] == str(source_dir(arch.root, arch.engine))
    assert (data["missing"], data["size_error"]) == (False, None)
    assert data["size_bytes"] > 0
    assert is_iso_utc(data["added_at"])
    assert is_iso_utc(data["last_synced_at"])
    assert data["last_sync_failure"] is None
    (pin,) = data["pins"]
    assert set(pin) == PIN_KEYS
    assert pin == {**stored["pins"][0], "pairings": [use_of(arch, "engine")]}
    assert pin["sha"] == arch.engine_sha
    assert (data["unpinned_commits"], data["notes"]) == ([], [])


def test_a_dependency_names_the_pairing_with_that_role(arch: Shelf) -> None:
    (pin,) = show(arch, arch.dep)["pins"]

    assert (pin["sha"], pin["pairings"]) == (arch.dep_sha, [use_of(arch, "dependency")])


def test_a_pairing_on_a_commit_with_no_pin_record_is_still_listed(arch: Shelf) -> None:
    drop_pins(arch.root, arch.engine.url)

    data = show(arch, arch.engine)

    assert data["pins"] == []
    assert data["unpinned_commits"] == [
        {
            "sha": arch.engine_sha,
            "pairings": [use_of(arch, "engine", closure_incomplete=True)],
        }
    ]


def test_a_missing_bare_repo_with_a_failed_sync_is_data(arch: Shelf) -> None:
    shutil.rmtree(source_dir(arch.root, arch.engine))
    plant_sync_failure(
        arch.root, arch.engine.url, at=FAILED, error="host unreachable", synced_at=None
    )

    data = show(arch, arch.engine)

    assert (data["missing"], data["size_bytes"], data["size_error"]) == (True, None, None)
    assert data["last_synced_at"] is None
    assert data["last_sync_failure"] == {"at": FAILED, "error": "host unreachable", "exit_code": 4}


def test_a_size_that_cannot_be_read_says_why(arch: Shelf) -> None:
    make_unwalkable(source_dir(arch.root, arch.engine).parent)

    data = show(arch, arch.engine)

    assert data["size_bytes"] is None
    assert "symlink" in data["size_error"]


def test_unreadable_pairings_leave_the_users_of_a_pin_unknown(arch: Shelf) -> None:
    make_unwalkable(arch.root / "pairings")

    data = show(arch, arch.engine)

    assert [pin["pairings"] for pin in data["pins"]] == [None]
    assert data["unpinned_commits"] is None
    assert "pairings not read" in " ".join(data["notes"])


def test_an_undeclared_url_gives_the_command_that_declares_it(arch: Shelf) -> None:
    envelope = refused("show", UNDECLARED, str(arch.root))

    assert UNDECLARED in envelope["message"]
    assert next_argvs(envelope) == [["llm-preserver", "sources", "add", UNDECLARED, str(arch.root)]]


@pytest.mark.parametrize(("url", "secrets"), USERINFO_LEAKS)
def test_a_refused_url_never_echoes_its_userinfo(arch: Shelf, url: str, secrets: list[str]) -> None:
    assert refused("show", url, str(arch.root))["next"] == []

    raw = invoke("show", url, str(arch.root), "--json")
    for secret in secrets:
        assert secret not in raw.stdout + raw.stderr
