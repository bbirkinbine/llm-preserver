"""Spec 0030 pass 4: the transfer phase logs and records its client.

Criteria 5-7 at the core seam (``pull_model``). A pull that transfers
logs the installed ``huggingface_hub`` / ``hf_xet`` versions once,
before its first ``downloading`` line; each ``downloading n of m`` line
names the requested transport; each newly transferred ``FileEntry``
carries that transport and the client versions. Entries whose bytes did
not come from this pull's own transfer (adopted, reused from staging,
copied from the local Hugging Face cache, archived by an earlier pull)
stay unknown (``None``) and are never back-filled. Checkpoint answer 2:
the cache probe now runs on every pull, ``--progress`` or not.

Harness: ``xet_fallback_shapes`` over the shared ``FakeHubClient``;
archives live in ``tmp_path``.
"""

import logging
from pathlib import Path
from typing import Any

import pytest
from fake_hub import FakeHubClient
from staging_shapes import new_archive
from xet_fallback_shapes import (
    HUB_FILES,
    Q4_BYTES,
    Q4_NAME,
    Q8_NAME,
    README_NAME,
    do_pull,
    entries_by_name,
    messages,
    model_dir,
    pin_client_versions,
    staging_leaf,
)

from llm_preserver.records import load_record, save_record

VERSION_LINE = "hugging face client: huggingface_hub 1.33.0, hf_xet 1.8.2"
BOTH_FILES = [f"*{Q4_NAME}", f"*{Q8_NAME}"]


def _client(**overrides: Any) -> Any:
    overrides.setdefault("files", HUB_FILES)
    return FakeHubClient(**overrides)


def _info_lines(caplog: pytest.LogCaptureFixture) -> list[str]:
    return messages(caplog, logging.INFO)


def _versions(hf_xet: str | None = "1.8.2") -> Any:
    from llm_preserver.records import ClientVersions

    return ClientVersions(huggingface_hub="1.33.0", hf_xet=hf_xet)


def _adoptable_q4(root: Path) -> None:
    """An unrecorded on-disk Q4 whose hash matches the hub: planning adopts it."""
    on_disk = model_dir(root) / "gguf" / Q4_NAME
    on_disk.parent.mkdir(parents=True)
    on_disk.write_bytes(Q4_BYTES)


# --- criterion 5: one version line, before the first transfer ----------------


def test_a_transferring_pull_logs_the_client_versions_once_before_the_first_download(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    pin_client_versions(monkeypatch)
    with caplog.at_level(logging.INFO):
        do_pull(new_archive(tmp_path), _client())

    lines = _info_lines(caplog)
    assert lines.count(VERSION_LINE) == 1
    first_download = next(i for i, line in enumerate(lines) if line.startswith("downloading "))
    assert lines.index(VERSION_LINE) < first_download


def test_the_version_line_says_when_hf_xet_is_not_installed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    pin_client_versions(monkeypatch, hf_xet=None)
    with caplog.at_level(logging.INFO):
        do_pull(new_archive(tmp_path), _client())

    expected = "hugging face client: huggingface_hub 1.33.0, hf_xet not installed"
    assert _info_lines(caplog).count(expected) == 1


def test_a_no_op_repull_logs_no_version_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    pin_client_versions(monkeypatch)
    root = new_archive(tmp_path)
    do_pull(root, _client())
    caplog.clear()

    with caplog.at_level(logging.INFO):
        do_pull(root, _client())

    assert not any(line.startswith("hugging face client") for line in _info_lines(caplog))


def test_an_adopt_only_pull_logs_no_version_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    pin_client_versions(monkeypatch)
    root = new_archive(tmp_path)
    _adoptable_q4(root)
    client = FakeHubClient(files=[(Q4_NAME, Q4_BYTES, True)])

    with caplog.at_level(logging.INFO):
        do_pull(root, client)

    assert client.download_calls == []  # positive control: nothing transferred
    assert not any(line.startswith("hugging face client") for line in _info_lines(caplog))


# --- criterion 6: each downloading line names the requested transport --------


def test_downloading_lines_name_the_client_default_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    pin_client_versions(monkeypatch)
    with caplog.at_level(logging.INFO):
        do_pull(new_archive(tmp_path), _client())

    lines = _info_lines(caplog)
    assert f"downloading 1 of 2: {Q4_NAME} (client default)" in lines
    assert f"downloading 2 of 2: {README_NAME} (client default)" in lines


def test_downloading_lines_name_plain_http_when_the_client_is_forced_onto_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    pin_client_versions(monkeypatch)
    with caplog.at_level(logging.INFO):
        do_pull(new_archive(tmp_path), _client(forced_http=True))

    lines = _info_lines(caplog)
    assert f"downloading 1 of 2: {Q4_NAME} (plain HTTP)" in lines
    assert f"downloading 2 of 2: {README_NAME} (plain HTTP)" in lines


# --- criterion 7: newly transferred entries record transport and versions ----


def test_newly_transferred_entries_record_client_default_and_the_versions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pin_client_versions(monkeypatch)
    root = new_archive(tmp_path)
    do_pull(root, _client())

    for name in (Q4_NAME, README_NAME):
        entry = entries_by_name(root)[name]
        assert entry.transport == "client-default", name
        assert entry.client_versions == _versions(), name


def test_entries_fetched_over_forced_plain_http_record_http(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pin_client_versions(monkeypatch)
    root = new_archive(tmp_path)
    do_pull(root, _client(forced_http=True))

    assert entries_by_name(root)[Q4_NAME].transport == "http"
    assert entries_by_name(root)[Q4_NAME].client_versions == _versions()


def test_entries_record_hf_xet_as_absent_when_it_is_not_installed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pin_client_versions(monkeypatch, hf_xet=None)
    root = new_archive(tmp_path)
    do_pull(root, _client(forced_http=True))

    assert entries_by_name(root)[Q4_NAME].client_versions == _versions(hf_xet=None)


def test_an_adopted_entry_keeps_an_unknown_transport(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pin_client_versions(monkeypatch)
    root = new_archive(tmp_path)
    _adoptable_q4(root)
    client = _client()
    do_pull(root, client, include=BOTH_FILES)

    assert Q4_NAME not in client.download_calls  # positive control: adopted
    entries = entries_by_name(root)
    assert (entries[Q4_NAME].transport, entries[Q4_NAME].client_versions) == (None, None)
    assert entries[Q8_NAME].transport == "client-default"


def test_a_file_reused_from_staging_keeps_an_unknown_transport(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Staging held the file at its declared size before the call: the
    # bytes came from an earlier attempt, not this pull's transfer.
    pin_client_versions(monkeypatch)
    root = new_archive(tmp_path)
    staged = staging_leaf(root) / Q4_NAME
    staged.parent.mkdir(parents=True)
    staged.write_bytes(Q4_BYTES)

    do_pull(root, _client())

    entries = entries_by_name(root)
    assert (entries[Q4_NAME].transport, entries[Q4_NAME].client_versions) == (None, None)
    assert entries[README_NAME].transport == "client-default"


def test_a_file_copied_from_the_local_hf_cache_keeps_an_unknown_transport(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Checkpoint answer 2: no --progress here, yet the probe decides.
    pin_client_versions(monkeypatch)
    root = new_archive(tmp_path)
    do_pull(root, _client(cached_paths={Q4_NAME}))

    entries = entries_by_name(root)
    assert (entries[Q4_NAME].transport, entries[Q4_NAME].client_versions) == (None, None)
    assert entries[README_NAME].transport == "client-default"


def test_a_previously_archived_entry_is_not_rewritten_by_a_later_pull(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pin_client_versions(monkeypatch)
    root = new_archive(tmp_path)
    do_pull(root, _client(forced_http=True))

    do_pull(root, _client(), include=BOTH_FILES)

    entries = entries_by_name(root)
    assert entries[Q4_NAME].transport == "http"
    assert entries[Q8_NAME].transport == "client-default"


def test_an_entry_with_an_unknown_transport_is_never_back_filled(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A pre-v6 entry (transport null) stays null when a later pull adds files.
    pin_client_versions(monkeypatch)
    root = new_archive(tmp_path)
    do_pull(root, _client())
    record = load_record(model_dir(root))
    for artifact in record.artifacts:
        for entry in artifact.files:
            entry.transport = None
            entry.client_versions = None
    save_record(record, model_dir(root))

    do_pull(root, _client(), include=BOTH_FILES)

    entries = entries_by_name(root)
    assert (entries[Q4_NAME].transport, entries[Q4_NAME].client_versions) == (None, None)
    assert entries[Q8_NAME].transport == "client-default"
