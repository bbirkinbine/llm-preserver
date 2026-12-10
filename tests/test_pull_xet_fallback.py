"""Spec 0030 pass 4: one plain-HTTP retry after a SHA-256 mismatch.

Criteria 10-12 at the core seam (``pull_model``), below the CLI. A file
with a hub-declared hash whose first fetch through the client's default
path mismatches is discarded (bytes and bookkeeping), warned about once,
and re-fetched exactly once over plain HTTP. A clean retry archives it
as ``http-fallback`` and the pull goes on unchanged; a second mismatch
stops without looping. Criteria 13-15 (no retry possible, one retry per
file) live in ``test_pull_xet_fallback_bounds.py``; exit codes in
``test_pull_xet_fallback_cli.py``.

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
    CORRUPT,
    HUB_FILES,
    Q4_BYTES,
    Q4_NAME,
    README_NAME,
    RETRY_CORRUPT,
    archive_tree,
    bookkeeping,
    corrupt_q4_client,
    do_pull,
    entries_by_name,
    fake_client,
    integrity_stop,
    messages,
    model_dir,
    pin_client_versions,
    sha,
    staging_leaf,
)


@pytest.fixture(autouse=True)
def _pinned_versions(monkeypatch: pytest.MonkeyPatch) -> None:
    pin_client_versions(monkeypatch)


class _StagingWitness(FakeHubClient):
    """Records what the staging leaf held at the moment of each retry call."""

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.at_retry: list[tuple[bool, bool]] = []

    def download_plain_http(self, repo_id, filename, revision, dest_dir, progress=None):
        leaf = Path(dest_dir)
        sidecar = leaf / ".cache" / "huggingface" / "download" / f"{filename}.metadata"
        self.at_retry.append(((leaf / filename).exists(), sidecar.exists()))
        return super().download_plain_http(repo_id, filename, revision, dest_dir, progress)


# --- criteria 10 and 11: discard, warn once, retry once, archive -----------


def test_a_mismatch_on_the_client_default_path_is_retried_once_over_plain_http(
    tmp_path: Path,
) -> None:
    client = corrupt_q4_client()
    do_pull(new_archive(tmp_path), client)

    assert client.plain_http_calls == [Q4_NAME]


def test_the_retry_fetches_the_pinned_commit_into_the_staging_leaf(tmp_path: Path) -> None:
    root = new_archive(tmp_path)
    client = corrupt_q4_client()
    do_pull(root, client)

    (call,) = client.plain_http_kwargs
    assert call["repo_id"] == client.repo_id
    assert call["revision"] == client.commit
    assert Path(call["dest_dir"]) == staging_leaf(root)


def test_the_corrupt_bytes_and_their_bookkeeping_are_gone_before_the_retry(
    tmp_path: Path,
) -> None:
    client = _StagingWitness(files=HUB_FILES, served_bytes={Q4_NAME: CORRUPT})
    do_pull(new_archive(tmp_path), client)

    assert client.at_retry == [(False, False)]  # (staged file, .metadata sidecar)


def test_a_clean_retry_archives_the_true_bytes_and_records_http_fallback(tmp_path: Path) -> None:
    root = new_archive(tmp_path)
    do_pull(root, corrupt_q4_client())

    entry = entries_by_name(root)[Q4_NAME]
    assert (model_dir(root) / entry.path).read_bytes() == Q4_BYTES
    assert entry.sha256 == sha(Q4_BYTES)
    assert entry.provenance == "verified"
    assert entry.transport == "http-fallback"


def test_a_clean_retry_records_the_client_versions_it_ran_with(tmp_path: Path) -> None:
    from llm_preserver.records import ClientVersions

    root = new_archive(tmp_path)
    do_pull(root, corrupt_q4_client())

    assert entries_by_name(root)[Q4_NAME].client_versions == ClientVersions(
        huggingface_hub="1.33.0", hf_xet="1.8.2"
    )


def test_the_mismatch_logs_one_warning_naming_the_file_and_both_hashes(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.INFO):
        do_pull(new_archive(tmp_path), corrupt_q4_client())

    (warning,) = messages(caplog, logging.WARNING)
    assert Q4_NAME in warning
    assert sha(Q4_BYTES) in warning  # declared
    assert sha(CORRUPT) in warning  # got
    assert "retrying once over plain HTTP" in warning


def test_the_retry_logs_its_own_downloading_line_after_the_warning(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.INFO):
        do_pull(new_archive(tmp_path), corrupt_q4_client())

    ordered = [r.getMessage() for r in caplog.records if r.name.startswith("llm_preserver")]
    retry_line = f"downloading 1 of 2: {Q4_NAME} (plain HTTP, retry)"
    assert ordered.count(retry_line) == 1
    warning_at = next(i for i, m in enumerate(ordered) if "retrying once" in m)
    assert warning_at < ordered.index(retry_line)


def test_files_after_a_retry_keep_the_client_default_path(tmp_path: Path) -> None:
    # Criterion 15: the retry never changes the transport of later files.
    root = new_archive(tmp_path)
    client = corrupt_q4_client()
    do_pull(root, client)

    assert client.download_calls == [Q4_NAME, README_NAME]
    assert entries_by_name(root)[README_NAME].transport == "client-default"


def test_a_clean_retry_leaves_the_same_archive_as_an_uncorrupted_pull(tmp_path: Path) -> None:
    # Criterion 11: the pull ends as it would have without the mismatch.
    clean_root, retried_root = tmp_path / "clean", tmp_path / "retried"
    do_pull(new_archive(clean_root), fake_client())
    do_pull(new_archive(retried_root), corrupt_q4_client())

    clean = archive_tree(clean_root / "archive")
    retried = archive_tree(retried_root / "archive")
    payload = [name for name in clean if name.endswith(Q4_NAME)]
    assert payload and all(retried[name] == clean[name] for name in payload)


# --- criterion 12: the retry mismatches too ----------------------------------


def test_a_second_mismatch_stops_with_an_integrity_error_naming_all_three_hashes(
    tmp_path: Path,
) -> None:
    error = integrity_stop(
        new_archive(tmp_path), corrupt_q4_client(plain_http_served_bytes={Q4_NAME: RETRY_CORRUPT})
    )

    message = str(error)
    assert Q4_NAME in message
    assert sha(Q4_BYTES) in message  # declared
    assert sha(CORRUPT) in message  # the client's default path
    assert sha(RETRY_CORRUPT) in message  # plain HTTP
    assert "plain HTTP" in message
    assert "never entered the archive" in message


def test_a_second_mismatch_is_not_retried_again(tmp_path: Path) -> None:
    client = corrupt_q4_client(plain_http_served_bytes={Q4_NAME: RETRY_CORRUPT})
    integrity_stop(new_archive(tmp_path), client)

    assert client.plain_http_calls == [Q4_NAME]
    assert client.download_calls == [Q4_NAME]  # the pull stopped there


def test_a_second_mismatch_discards_the_retried_bytes_and_writes_nothing(tmp_path: Path) -> None:
    root = new_archive(tmp_path)
    integrity_stop(root, corrupt_q4_client(plain_http_served_bytes={Q4_NAME: RETRY_CORRUPT}))

    assert not (staging_leaf(root) / Q4_NAME).exists()
    assert not bookkeeping(root, Q4_NAME).exists()
    assert archive_tree(root) == {}
