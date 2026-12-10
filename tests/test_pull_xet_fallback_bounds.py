"""Spec 0030 pass 4: when the plain-HTTP retry does not happen, or stops.

Criteria 13-15 at the core seam (``pull_model``), split from
``test_pull_xet_fallback.py`` (300-line rule). A first attempt that was
already plain HTTP is never retried and keeps today's message; a file
over the plain-HTTP limit cannot be retried, whether planning knows its
size or the retry call refuses it, and either way the stop is an
integrity stop, never spec 0028's limit refusal; a hub-hashless file is
never retried; each mismatching file gets its own single retry.

Harness: ``xet_fallback_shapes`` over the shared ``FakeHubClient``;
archives live in ``tmp_path``.
"""

import logging
from pathlib import Path

import pytest
from huggingface_hub import constants as hf_constants
from staging_shapes import new_archive
from xet_fallback_shapes import (
    CORRUPT,
    Q4_BYTES,
    Q4_NAME,
    Q8_NAME,
    README_NAME,
    archive_tree,
    corrupt_q4_client,
    do_pull,
    entries_by_name,
    fake_client,
    integrity_stop,
    messages,
    pin_client_versions,
    sha,
)

import llm_preserver.hub as hub


@pytest.fixture(autouse=True)
def _pinned_versions(monkeypatch: pytest.MonkeyPatch) -> None:
    pin_client_versions(monkeypatch)


# --- criterion 13: a plain-HTTP first attempt is never retried ---------------


def test_a_mismatch_over_forced_plain_http_is_not_retried(tmp_path: Path) -> None:
    client = corrupt_q4_client(forced_http=True)
    with pytest.raises(hub.PullIntegrityError):
        do_pull(new_archive(tmp_path), client)

    assert client.plain_http_calls == []


def test_a_mismatch_over_forced_plain_http_keeps_the_existing_message(tmp_path: Path) -> None:
    error = integrity_stop(new_archive(tmp_path), corrupt_q4_client(forced_http=True))

    assert str(error) == (
        f"sha256 mismatch for {Q4_NAME} after download: hub declared {sha(Q4_BYTES)}, "
        f"local hash is {sha(CORRUPT)}; the file never entered the archive — retry the pull"
    )


def test_a_mismatch_over_forced_plain_http_logs_no_retry_warning(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.INFO), pytest.raises(hub.PullIntegrityError):
        do_pull(new_archive(tmp_path), corrupt_q4_client(forced_http=True))

    assert not any("retrying" in m for m in messages(caplog, logging.WARNING))


# --- criterion 14: over the plain-HTTP limit, no retry is possible -----------


def test_a_mismatch_on_a_file_over_the_plain_http_limit_is_not_retried(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(hf_constants, "MAX_HTTP_DOWNLOAD_SIZE", len(Q4_BYTES) - 1)
    client = corrupt_q4_client()
    error = integrity_stop(new_archive(tmp_path), client)

    assert client.plain_http_calls == []
    message = str(error)
    assert Q4_NAME in message
    assert sha(Q4_BYTES) in message
    assert sha(CORRUPT) in message
    assert "fallback" in message
    assert "unavailable" in message
    assert "limit" in message


def test_a_file_exactly_at_the_plain_http_limit_is_still_retried(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The client refuses only sizes strictly over the limit.
    monkeypatch.setattr(hf_constants, "MAX_HTTP_DOWNLOAD_SIZE", len(Q4_BYTES))
    client = corrupt_q4_client()
    do_pull(new_archive(tmp_path), client)

    assert client.plain_http_calls == [Q4_NAME]


def test_a_retry_refused_by_the_plain_http_limit_is_an_integrity_stop_not_a_user_error(
    tmp_path: Path,
) -> None:
    root = new_archive(tmp_path)
    client = corrupt_q4_client(plain_http_too_large={Q4_NAME})
    error = integrity_stop(root, client)

    assert not isinstance(error, hub.PullUserError)  # PullHttpLimitError is one
    message = str(error)
    assert Q4_NAME in message
    assert sha(Q4_BYTES) in message
    assert sha(CORRUPT) in message
    assert "fallback" in message
    assert "unavailable" in message
    assert archive_tree(root) == {}


# --- criterion 15: never a hashless file, one retry per file -----------------


def test_a_hashless_file_served_different_bytes_is_never_retried(tmp_path: Path) -> None:
    root = new_archive(tmp_path)
    served = b"a different readme\n"
    client = fake_client(served_bytes={README_NAME: served})
    do_pull(root, client)

    assert client.plain_http_calls == []
    entry = entries_by_name(root)[README_NAME]
    assert entry.provenance == "hashed-locally"
    assert entry.transport == "client-default"


def test_each_mismatching_file_gets_its_own_single_retry(tmp_path: Path) -> None:
    root = new_archive(tmp_path)
    client = fake_client(served_bytes={Q4_NAME: CORRUPT, Q8_NAME: CORRUPT})
    do_pull(root, client, include=[f"*{Q4_NAME}", f"*{Q8_NAME}"])

    assert client.plain_http_calls == [Q4_NAME, Q8_NAME]
    entries = entries_by_name(root)
    assert entries[Q4_NAME].transport == entries[Q8_NAME].transport == "http-fallback"
    assert entries[README_NAME].transport == "client-default"
