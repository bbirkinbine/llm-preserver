"""``sources.json`` versions: schema 2, the newer-readable path, the writer rule.

Spec 0034 criteria 1, 2 and 7, with Planning decisions D1-D3.
``sources.json`` moves to ``schema_version`` 2 with
``min_reader_version`` 1: a v1 file loads as before and every save
writes 2 and 1. A file whose ``schema_version`` is newer than the tool
but whose ``min_reader_version`` is not is *read* by the lenient
``read_sources`` (read-only callers), ignoring unknown fields at every
nesting level; the strict ``load_sources`` (every writer) still refuses
it at exit 1 with the upgrade message, so no tool rewrites a file whose
fields it does not know. A newer-readable file that fails validation is
reported as newer, never as invalid. ``save_sources`` refuses a model
newer than the tool, as a backstop.

``SourceEntry.failed_since_success()`` answers "is the last sync a
failure": the failure when it is newer than the last success (or there
is no success), else None.

API pinned here: ``llm_preserver.sources.store.read_sources(root)``,
``load_sources(root)``, ``save_sources(root, model)``;
``llm_preserver.sources.models.SOURCES_SCHEMA_VERSION`` (2),
``SourcesFile.min_reader_version``, ``SourceEntry.last_sync_failure``
(``{at, error, exit_code}``) and ``SourceEntry.failed_since_success()``.

Expected red (test-first): no ``read_sources`` (ImportError), no
``last_sync_failure`` or ``failed_since_success`` (validation error or
AttributeError), and a save that writes schema 1 or raises nothing
(behavior-level AssertionError).
"""

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
from sources_shapes import (
    future_keys,
    new_archive,
    newer_readable_sources,
    sources_json,
    with_future_sources_fields,
)

URL = "https://github.com/ggml-org/llama.cpp"
PATH = "sources/github.com/ggml-org/llama.cpp.git"
SHA = "ab" * 20
SUB_SHA = "cd" * 20
SUBMODULE_REF = {
    "ref_version": 1,
    "kind": "commit",
    "target": "https://github.com/ggml-org/ggml",
    "pin": SUB_SHA,
    "target_schema_version": 2,
}
UNRESOLVED = {
    "path": "vendor/legacy",
    "url": "http://example.test/acme/legacy",
    "sha": "ef" * 20,
    "reason": "plain http is never fetched",
}
FAILURE = {"at": "2026-12-01T10:00:00Z", "error": "fetching failed: boom", "exit_code": 4}


def entry(**overrides: object) -> dict[str, object]:
    """One ``sources.json`` entry in its JSON shape, every nested level present."""
    content: dict[str, object] = {
        "url": URL,
        "path": PATH,
        "added_at": "2026-11-01T09:00:00Z",
        "last_synced_at": "2026-11-20T09:00:00Z",
        "last_sync_failure": dict(FAILURE),
        "pins": [
            {
                "sha": SHA,
                "pinned_at": "2026-11-02T09:00:00Z",
                "submodules": [dict(SUBMODULE_REF)],
                "unresolved": [dict(UNRESOLVED)],
            }
        ],
    }
    content.update(overrides)
    return content


def write_sources(root: Path, content: object) -> Path:
    path = root / "sources" / "sources.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(content, indent=2) + "\n", encoding="utf-8")
    return path


def current_file() -> dict[str, object]:
    return {"schema_version": 2, "min_reader_version": 1, "sources": [entry()]}


# --- T2/T3: the newer-readable file. ---


def test_read_sources_reads_a_newer_readable_file_dropping_unknown_fields_at_every_level(
    tmp_path: Path,
) -> None:
    from llm_preserver.sources.store import read_sources

    root = new_archive(tmp_path)
    write_sources(root, current_file())
    written = newer_readable_sources(root)
    assert future_keys(written)  # precondition: the unknown fields are on disk

    dumped = read_sources(root).model_dump(mode="json")

    assert future_keys(dumped) == []
    (read,) = dumped["sources"]
    assert (read["url"], read["path"]) == (URL, PATH)
    assert read["last_synced_at"] == "2026-11-20T09:00:00Z"
    assert read["last_sync_failure"] == FAILURE
    (stored,) = read["pins"]
    assert stored["sha"] == SHA
    assert stored["submodules"] == [SUBMODULE_REF]
    assert stored["unresolved"] == [UNRESOLVED]


def test_load_sources_refuses_a_newer_readable_file_with_the_upgrade_message(
    tmp_path: Path,
) -> None:
    # Every writer loads through load_sources: a rewrite would drop the
    # fields this tool does not know.
    from llm_preserver.sources.errors import SourceError
    from llm_preserver.sources.store import load_sources

    root = new_archive(tmp_path)
    write_sources(root, current_file())
    newer_readable_sources(root)

    with pytest.raises(SourceError) as info:
        load_sources(root)

    assert info.value.exit_code == 1  # type: ignore[attr-defined]
    message = str(info.value).lower()
    assert "newer" in message
    assert "upgrade" in message


@pytest.mark.parametrize(
    "content",
    [
        # Readable by version, but a shape this tool cannot validate.
        with_future_sources_fields({"schema_version": 2, "sources": [entry(url=5)]}),
        {"schema_version": 3, "min_reader_version": 2, "sources": "renamed in a later version"},
        # A malformed min_reader_version (D3).
        {"schema_version": 3, "min_reader_version": "two", "sources": []},
        {"schema_version": 3, "min_reader_version": 0, "sources": []},
    ],
    ids=["bad-entry", "bad-sources", "min-not-int", "min-zero"],
)
def test_a_newer_file_read_sources_cannot_use_is_reported_as_newer_not_invalid(
    tmp_path: Path, content: object
) -> None:
    from llm_preserver.sources.errors import SourceError
    from llm_preserver.sources.store import read_sources

    root = new_archive(tmp_path)
    write_sources(root, content)

    with pytest.raises(SourceError) as info:
        read_sources(root)

    assert info.value.exit_code == 1  # type: ignore[attr-defined]
    message = str(info.value).lower()
    assert "newer" in message
    assert "upgrade" in message
    assert "not a valid" not in message


# --- T4/T5: what a save writes. ---


def test_a_v1_file_loads_and_saves_as_schema_two_min_reader_one(tmp_path: Path) -> None:
    from llm_preserver.sources.store import load_sources, save_sources

    root = new_archive(tmp_path)
    v1_entry = {key: value for key, value in entry().items() if key != "last_sync_failure"}
    for stored in v1_entry["pins"]:  # type: ignore[attr-defined]
        for reference in stored["submodules"]:
            reference["target_schema_version"] = 1
    write_sources(root, {"schema_version": 1, "sources": [v1_entry]})

    save_sources(root, load_sources(root))

    saved = sources_json(root)
    assert (saved.get("schema_version"), saved.get("min_reader_version")) == (2, 1)
    (kept,) = saved["sources"]  # type: ignore[misc]
    assert kept.get("last_sync_failure", "absent") is None
    assert {key: kept[key] for key in v1_entry} == v1_entry


def test_save_sources_refuses_a_model_newer_than_the_tool(tmp_path: Path) -> None:
    from llm_preserver.sources.errors import SourceError
    from llm_preserver.sources.models import SOURCES_SCHEMA_VERSION, SourcesFile
    from llm_preserver.sources.store import save_sources

    root = new_archive(tmp_path)
    path = write_sources(root, current_file())
    before = path.read_bytes()

    with pytest.raises(SourceError):
        save_sources(root, SourcesFile(schema_version=SOURCES_SCHEMA_VERSION + 1))

    assert path.read_bytes() == before


# --- failed_since_success (criterion 3's "newer than its last success"). ---


@pytest.mark.parametrize(
    ("synced_at", "failed"),
    [
        ("2026-11-20T09:00:00Z", True),  # the failure (12-01) is newer
        ("2026-12-02T09:00:00Z", False),  # a later sync succeeded
        (None, True),  # never synced
    ],
    ids=["failure-newer", "success-newer", "no-success"],
)
def test_failed_since_success_is_the_failure_only_when_it_is_newer_than_the_last_success(
    synced_at: str | None, failed: bool
) -> None:
    from llm_preserver.sources.models import SourceEntry, SyncFailure

    content = entry(last_synced_at=synced_at, pins=[])
    content["last_sync_failure"] = SyncFailure.model_validate(FAILURE)
    loaded = SourceEntry.model_validate(content)

    found = loaded.failed_since_success()

    if failed:
        assert found is not None
        assert found.at == datetime(2026, 12, 1, 10, 0, tzinfo=UTC)
        assert (found.error, found.exit_code) == (FAILURE["error"], FAILURE["exit_code"])
    else:
        assert found is None


def test_an_entry_with_no_recorded_failure_has_not_failed_since_success() -> None:
    from llm_preserver.sources.models import SourceEntry

    content = {k: v for k, v in entry(pins=[]).items() if k != "last_sync_failure"}
    loaded = SourceEntry.model_validate(content)

    assert loaded.failed_since_success() is None
    assert loaded.last_sync_failure is None


@pytest.mark.parametrize("version", ["3", 3.0, "2"])
def test_a_version_that_is_not_a_strict_int_is_invalid_never_current(
    tmp_path: Path, version: object
) -> None:
    """Lax int coercion would pass "3" as current and let a writer fetch first."""
    from llm_preserver.sources.errors import SourceError
    from llm_preserver.sources.store import load_sources, read_sources, sources_file

    root = new_archive(tmp_path)
    path = sources_file(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"schema_version": version, "sources": []}), encoding="utf-8")

    for loader in (load_sources, read_sources):
        with pytest.raises(SourceError) as info:
            loader(root)
        assert "not a valid sources.json" in str(info.value)
