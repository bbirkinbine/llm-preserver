"""Spec 0030 review round: what the retry's messages and hash comparison claim.

Each test pins a guard a mutation sweep showed was free to change:

- the retry compares against the hub hash case-insensitively, as the
  first attempt does — an upper-case hub hash must not turn a good
  retry into exit 5;
- a hub path carrying control characters is refused before any
  transfer, so the WARNING's scrub is defense in depth;
- the WARNING and the both-attempts stop say what the tool observed
  about the first bytes. Bytes the local Hugging Face cache or an
  earlier attempt's staging supplied did not come "over the client's
  default path" in this process, and the messages are what an issue
  #85-style investigation reads.
"""

import dataclasses
import logging
from pathlib import Path

import pytest
from fake_hub import FakeHubClient
from staging_shapes import new_archive
from xet_fallback_shapes import (
    CORRUPT,
    Q4_BYTES,
    Q4_NAME,
    RETRY_CORRUPT,
    corrupt_q4_client,
    do_pull,
    entries_by_name,
    fake_client,
    integrity_stop,
    messages,
    pin_client_versions,
    staging_leaf,
)

import llm_preserver.hub as hub


@pytest.fixture(autouse=True)
def _pinned_versions(monkeypatch: pytest.MonkeyPatch) -> None:
    pin_client_versions(monkeypatch)


class _UpperCaseHashes(FakeHubClient):
    """A hub double that publishes its SHA-256s in upper case."""

    def repo_info(self, repo_id, revision=None):
        info = super().repo_info(repo_id, revision)
        files = [
            dataclasses.replace(f, sha256=f.sha256.upper() if f.sha256 else None)
            for f in info.files
        ]
        return dataclasses.replace(info, files=files)


def test_a_good_retry_against_an_upper_case_hub_hash_is_archived(tmp_path: Path) -> None:
    from xet_fallback_shapes import HUB_FILES

    client = _UpperCaseHashes(files=HUB_FILES, served_bytes={Q4_NAME: CORRUPT})

    root = new_archive(tmp_path)
    do_pull(root, client)

    assert client.plain_http_calls == [Q4_NAME]
    assert entries_by_name(root)[Q4_NAME].transport == "http-fallback"


def test_a_control_character_hub_path_is_refused_before_any_retry_can_echo_it(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Why the WARNING's ``clean_text`` is defense in depth, not the only guard.

    ``FileEntry``'s path validator rejects exactly the characters
    ``clean_text`` scrubs (C0, DEL, C1), and planning applies it before any
    transfer, so a hostile name never reaches the mismatch WARNING.
    """
    hostile = "tiny-chat-\x1b[2Jforged-Q4_K_M.gguf"
    client = FakeHubClient(files=[(hostile, Q4_BYTES, True)], served_bytes={hostile: CORRUPT})

    with caplog.at_level(logging.INFO), pytest.raises(hub.PullUserError):
        do_pull(new_archive(tmp_path), client, include=["*Q4_K_M.gguf"])

    assert client.plain_http_calls == []
    assert messages(caplog, logging.WARNING) == []


def test_a_mismatch_in_a_cache_copy_says_the_cache_supplied_it(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    client = corrupt_q4_client(cached_paths=[Q4_NAME])

    with caplog.at_level(logging.INFO):
        do_pull(new_archive(tmp_path), client)

    (warning,) = messages(caplog, logging.WARNING)
    assert "local Hugging Face cache" in warning
    assert "client's default path" not in warning


def test_a_mismatch_in_already_staged_bytes_says_staging_held_them(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    root = new_archive(tmp_path)
    leaf = staging_leaf(root)
    leaf.mkdir(parents=True)
    (leaf / Q4_NAME).write_bytes(CORRUPT)  # same length as Q4_BYTES
    assert len(CORRUPT) == len(Q4_BYTES)

    with caplog.at_level(logging.INFO):
        do_pull(root, corrupt_q4_client())

    (warning,) = messages(caplog, logging.WARNING)
    assert "staging already held" in warning
    assert "client's default path" not in warning


def test_a_fresh_download_mismatch_still_names_the_client_default_path(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.INFO):
        do_pull(new_archive(tmp_path), corrupt_q4_client())

    (warning,) = messages(caplog, logging.WARNING)
    assert "client's default path" in warning


def test_the_both_attempts_stop_names_the_cache_copy_as_the_first_attempt(
    tmp_path: Path,
) -> None:
    client = fake_client(
        served_bytes={Q4_NAME: CORRUPT},
        plain_http_served_bytes={Q4_NAME: RETRY_CORRUPT},
        cached_paths=[Q4_NAME],
    )

    message = str(integrity_stop(new_archive(tmp_path), client))

    assert "local Hugging Face cache" in message
    assert "client's default path" not in message


# --- checkpoint 2026-12-10: reused bytes are retried even on a plain-HTTP pull


def test_a_corrupt_cache_copy_on_a_plain_http_pull_is_fetched_once_from_the_network(
    tmp_path: Path,
) -> None:
    """Otherwise every re-run copies the same bad bytes and "retry the pull" never works."""
    client = corrupt_q4_client(forced_http=True, cached_paths=[Q4_NAME])

    root = new_archive(tmp_path)
    do_pull(root, client)

    assert client.plain_http_calls == [Q4_NAME]
    assert entries_by_name(root)[Q4_NAME].transport == "http-fallback"


def test_corrupt_staged_bytes_on_a_plain_http_pull_are_fetched_once_from_the_network(
    tmp_path: Path,
) -> None:
    root = new_archive(tmp_path)
    leaf = staging_leaf(root)
    leaf.mkdir(parents=True)
    (leaf / Q4_NAME).write_bytes(CORRUPT)
    client = corrupt_q4_client(forced_http=True)

    do_pull(root, client)

    assert client.plain_http_calls == [Q4_NAME]
    assert entries_by_name(root)[Q4_NAME].transport == "http-fallback"
