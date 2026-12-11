"""``sources/sources.json``: versioned load, atomic save, its own claim.

Spec 0031 criteria 7 and 9c. A newer ``schema_version`` is reported as
newer at exit 1 ("upgrade"), never as corrupt (issue #69 precedent),
even when the rest of the file is a shape this tool cannot parse. A
save is atomic: a failure mid-save leaves the previous file whole.
Every read-modify-write holds a short claim on ``sources/`` (marker
``sources/.llm-preserver-pull.json``, never under ``.staging/``), so a
held claim stops an ``add`` from writing its entry.

API pinned here: ``load_sources(root)`` returns a model whose
``sources`` list holds the entries; ``save_sources(root, model)``.

Expected red (test-first): ``llm_preserver.sources`` does not exist
(ModuleNotFoundError naming the planned package).
"""

import json
import os
from collections.abc import Callable
from pathlib import Path

import pytest
from git_shapes import make_upstream
from pull_claim_shapes import OTHER_USER_PID, holder, install_kill, pin_host, plant
from sources_shapes import add_upstream, new_archive, sources_json

SOURCES_JSON = Path("sources") / "sources.json"


def write_sources_json(root: Path, content: object) -> None:
    path = root / SOURCES_JSON
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(content), encoding="utf-8")


@pytest.mark.parametrize("reader", ["load_sources", "read_sources"])
@pytest.mark.parametrize(
    "content",
    [
        {"schema_version": 99, "sources": []},
        # A future shape this tool cannot validate is still "newer".
        {"schema_version": 99, "repos": {"renamed": "in a later version"}},
        # min_reader_version newer than the tool: refused as today (spec 0034).
        {"schema_version": 99, "min_reader_version": 98, "sources": []},
    ],
)
def test_a_newer_sources_json_is_reported_as_newer_not_corrupt(
    tmp_path: Path, content: object, reader: str
) -> None:
    # Spec 0034: the strict loader (writers) and the lenient reader
    # (read-only callers) both refuse a file that needs a newer reader.
    from llm_preserver.sources import store
    from llm_preserver.sources.errors import SourceError

    root = new_archive(tmp_path)
    write_sources_json(root, content)

    with pytest.raises(SourceError) as info:
        getattr(store, reader)(root)

    assert info.value.exit_code == 1  # type: ignore[attr-defined]
    message = str(info.value).lower()
    assert "newer" in message
    assert "upgrade" in message
    assert "corrupt" not in message


def test_an_archive_without_sources_loads_as_empty_and_creates_nothing(tmp_path: Path) -> None:
    from llm_preserver.sources.store import load_sources

    root = new_archive(tmp_path)

    loaded = load_sources(root)

    assert list(loaded.sources) == []  # type: ignore[attr-defined]
    assert not (root / "sources").exists()


def test_a_failed_save_leaves_the_previous_file_whole(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from llm_preserver.sources.errors import SourceError
    from llm_preserver.sources.store import load_sources, save_sources

    root = new_archive(tmp_path)
    add_upstream(root, make_upstream(tmp_path).url)
    before = (root / SOURCES_JSON).read_bytes()
    loaded = load_sources(root)
    loaded.sources.clear()  # type: ignore[attr-defined]

    def refuse(*args: object, **kwargs: object) -> None:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(os, "replace", refuse)
    monkeypatch.setattr(os, "rename", refuse)
    with pytest.raises(SourceError) as info:
        save_sources(root, loaded)

    assert info.value.exit_code == 3  # type: ignore[attr-defined]
    assert (root / SOURCES_JSON).read_bytes() == before
    assert list((root / "sources").glob(".sources.json.*.tmp")) == []


def test_a_held_sources_claim_stops_an_add_from_writing_its_entry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from llm_preserver.sources.errors import SourceError

    root = new_archive(tmp_path)
    first = make_upstream(tmp_path)
    add_upstream(root, first.url)
    before = (root / SOURCES_JSON).read_bytes()
    pin_host(monkeypatch)
    install_kill(monkeypatch)
    plant(root / "sources" / ".llm-preserver-pull.json", holder(tmp_path, pid=OTHER_USER_PID))
    second = make_upstream(tmp_path, repo="other-engine")
    waits = record_waits(monkeypatch)

    with pytest.raises(SourceError) as info:
        add_upstream(root, second.url)

    assert info.value.exit_code == 3  # type: ignore[attr-defined]
    assert (root / SOURCES_JSON).read_bytes() == before
    # It retried for about 5 seconds before refusing (criterion 9c).
    assert 4.5 <= sum(waits) <= 5.5, waits


def record_waits(
    monkeypatch: pytest.MonkeyPatch, on_wait: Callable[[int], None] | None = None
) -> list[float]:
    """Replace the ``sources.json`` claim's retry sleep; return the waits asked for."""
    from llm_preserver.sources import store

    waits: list[float] = []

    def fake_sleep(seconds: float) -> None:
        waits.append(seconds)
        if on_wait is not None:
            on_wait(len(waits))

    monkeypatch.setattr(store, "claim_sleep", fake_sleep)
    return waits


def test_a_briefly_held_sources_claim_is_waited_out(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = new_archive(tmp_path)
    first = make_upstream(tmp_path)
    add_upstream(root, first.url)
    pin_host(monkeypatch)
    install_kill(monkeypatch)
    claim = root / "sources" / ".llm-preserver-pull.json"
    plant(claim, holder(tmp_path, pid=OTHER_USER_PID))
    second = make_upstream(tmp_path, repo="other-engine")

    def release_after_three(count: int) -> None:
        if count == 3:
            claim.unlink()

    waits = record_waits(monkeypatch, release_after_three)

    add_upstream(root, second.url)

    assert len(waits) == 3
    assert [e["url"] for e in sources_json(root)["sources"]] == [first.url, second.url]  # type: ignore[union-attr]


def test_a_sync_whose_stamp_cannot_be_written_keeps_its_moves(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from sources_shapes import sync

    root = new_archive(tmp_path)
    upstream = make_upstream(tmp_path)
    add_upstream(root, upstream.url)
    before = (root / SOURCES_JSON).read_bytes()
    new_tip = upstream.commit()
    pin_host(monkeypatch)
    install_kill(monkeypatch)
    plant(root / "sources" / ".llm-preserver-pull.json", holder(tmp_path, pid=OTHER_USER_PID))
    record_waits(monkeypatch)

    result = sync(root)

    (repo,) = result.repos  # type: ignore[attr-defined]
    assert repo.error is None
    assert [(m.ref, m.new) for m in repo.moved] == [("refs/heads/main", new_tip)]
    assert repo.stamp_error
    assert repo.to_dict()["stamp_error"] == repo.stamp_error
    assert repo.to_dict()["moved"]
    assert result.exit_code == 3  # type: ignore[attr-defined]
    assert (root / SOURCES_JSON).read_bytes() == before


def test_the_sources_claim_is_released_after_a_write(tmp_path: Path) -> None:
    root = new_archive(tmp_path)

    add_upstream(root, make_upstream(tmp_path).url)

    assert [entry["url"] for entry in sources_json(root)["sources"]]  # type: ignore[union-attr]
    assert not (root / "sources" / ".llm-preserver-pull.json").exists()
    assert not (root / ".staging").exists()
