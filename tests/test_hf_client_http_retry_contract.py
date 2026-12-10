"""The plain-HTTP retry fetch against the real Hugging Face client (spec 0030, pass 2).

After a SHA-256 mismatch on a file fetched through the client's default
(Xet-eligible) path, the pull re-fetches that one file with
``HubClient.download_plain_http``: Xet off for the call, the client's
own read size, and ``force_download=True``. Without the last one,
local-dir mode copies the file from the global HF cache (or keeps a
staged copy at the same commit), so a corrupt copy would be "retried"
without touching the network (installed 1.33.0 source,
``_hf_hub_download_to_local_dir``, Apache-2.0, read 2026-12-10).

These tests reuse the spec 0028 harness: the fake endpoint advertises
the file as Xet-backed, and spies on ``http_get`` and ``xet_get`` prove
which path each call took. A control proves an uncapped ``download``
of the same file reaches ``xet_get``, so "never reached ``xet_get``"
cannot pass on a fake that never offered Xet.

Also pinned here: the ordinary uncapped ``download`` with the user's
own ``HF_HUB_DISABLE_XET`` set and a file over the plain-HTTP limit is
an exit-2 message naming the variable (checkpoint answer 4), not the
client's bare ``ValueError`` traceback.
"""

from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from hf_offline_shapes import COMMIT, FILENAME, REPO_ID, RecordingSink, install_offline_hub
from huggingface_hub import constants as hf_constants
from huggingface_hub import file_download, hf_hub_download
from test_hf_client_rate_xet_contract import BODY, _capped, _max_rate, _XetEndpoint, _XetReached
from throttle_shapes import SteppingClock

import llm_preserver.hub as hub
from llm_preserver.hub.http_path import chunk_size_for

# Same length as BODY, different bytes: only content can tell them apart.
WRONG = b"\x00" * len(BODY)


@dataclass
class XetHarness:
    """The offline hub, its endpoint, and what each transfer function saw."""

    endpoint: _XetEndpoint
    http_get: list[tuple[bool, int]]
    xet_get: list[dict[str, object]]


class _Boom(Exception):
    """Raised inside the plain-HTTP call; outside every mapped exception family."""


@pytest.fixture
def xet(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[XetHarness]:
    """The real client offline, Xet enabled and advertised, both transfers spied on."""
    pytest.importorskip("hf_xet")
    endpoint = _XetEndpoint(BODY)
    harness = XetHarness(endpoint=endpoint, http_get=[], xet_get=[])
    real_http_get = file_download.http_get

    def spy_http_get(*args: Any, **kwargs: Any) -> None:
        harness.http_get.append((hf_constants.HF_HUB_DISABLE_XET, hf_constants.DOWNLOAD_CHUNK_SIZE))
        real_http_get(*args, **kwargs)

    def spy_xet_get(**kwargs: object) -> None:
        harness.xet_get.append(kwargs)
        raise _XetReached

    with install_offline_hub(tmp_path, monkeypatch, endpoint):
        monkeypatch.setattr(hf_constants, "HF_HUB_DISABLE_XET", False)
        monkeypatch.setattr(file_download, "http_get", spy_http_get)
        monkeypatch.setattr(file_download, "xet_get", spy_xet_get)
        yield harness


def test_control_a_default_download_of_the_fake_file_reaches_xet_get(
    xet: XetHarness, tmp_path: Path
) -> None:
    """Without this, the "never xet_get" assertions below prove nothing."""
    with pytest.raises(_XetReached):
        hub.HubClient().download(REPO_ID, FILENAME, COMMIT, tmp_path / "staging")

    assert len(xet.xet_get) == 1
    assert xet.http_get == []


def test_plain_http_retry_of_a_xet_file_reaches_http_get_and_never_xet_get(
    xet: XetHarness, tmp_path: Path
) -> None:
    """Criterion 10: the retry is plain HTTP even where the client would pick Xet."""
    downloaded = hub.HubClient().download_plain_http(
        REPO_ID, FILENAME, COMMIT, tmp_path / "staging"
    )

    assert xet.xet_get == []
    assert len(xet.http_get) == 1
    assert downloaded.read_bytes() == BODY


def test_plain_http_retry_reads_at_the_clients_own_chunk_size(
    xet: XetHarness, tmp_path: Path
) -> None:
    """Criterion 10: the client's normal read size, not a cap's 100 ms read."""
    default_chunk = hf_constants.DOWNLOAD_CHUNK_SIZE

    hub.HubClient().download_plain_http(REPO_ID, FILENAME, COMMIT, tmp_path / "staging")

    assert xet.http_get == [(True, default_chunk)]
    assert hf_constants.DOWNLOAD_CHUNK_SIZE is default_chunk


def test_plain_http_retry_fetches_from_the_network_past_a_corrupt_hf_cache_copy(
    xet: XetHarness, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The ``force_download=True`` guard: a cached copy is never the retry's answer.

    The global HF cache holds wrong bytes for this file at this commit.
    The default path copies them (the control half); the retry must
    return the server's bytes over ``http_get``. A mutation dropping
    ``force_download=True`` from ``download_plain_http`` makes the
    retry return ``WRONG`` and fails this test.
    """
    xet.endpoint.body = WRONG
    monkeypatch.setattr(hf_constants, "HF_HUB_DISABLE_XET", True)
    hf_hub_download(repo_id=REPO_ID, filename=FILENAME, revision=COMMIT)
    monkeypatch.setattr(hf_constants, "HF_HUB_DISABLE_XET", False)
    xet.endpoint.body = BODY
    xet.http_get.clear()
    client = hub.HubClient()
    assert client.cached_locally(REPO_ID, FILENAME, COMMIT) is True

    copied = client.download(REPO_ID, FILENAME, COMMIT, tmp_path / "default-staging")
    assert copied.read_bytes() == WRONG
    assert xet.http_get == []

    retried = client.download_plain_http(REPO_ID, FILENAME, COMMIT, tmp_path / "retry-staging")

    assert retried.read_bytes() == BODY
    assert len(xet.http_get) == 1
    assert xet.xet_get == []


def test_plain_http_retry_refetches_over_a_staged_copy_at_the_same_commit(
    xet: XetHarness, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The same guard for the staging dir: a leftover first attempt is not reused.

    Local-dir mode returns a staged file whose bookkeeping names this
    commit without any request; ``force_download=True`` is what makes
    the retry fetch anyway.
    """
    staging = tmp_path / "staging"
    xet.endpoint.body = WRONG
    monkeypatch.setattr(hf_constants, "HF_HUB_DISABLE_XET", True)
    first = hub.HubClient().download(REPO_ID, FILENAME, COMMIT, staging)
    assert first.read_bytes() == WRONG
    monkeypatch.setattr(hf_constants, "HF_HUB_DISABLE_XET", False)
    xet.endpoint.body = BODY
    xet.http_get.clear()

    retried = hub.HubClient().download_plain_http(REPO_ID, FILENAME, COMMIT, staging)

    assert retried.read_bytes() == BODY
    assert len(xet.http_get) == 1


@pytest.mark.parametrize("entry_value", [False, True], ids=["xet-on", "xet-off"])
def test_plain_http_retry_restores_the_xet_switch_after_success(
    xet: XetHarness, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, entry_value: bool
) -> None:
    """A user's own ``HF_HUB_DISABLE_XET`` survives the retry, whichever way it was set."""
    monkeypatch.setattr(hf_constants, "HF_HUB_DISABLE_XET", entry_value)
    default_chunk = hf_constants.DOWNLOAD_CHUNK_SIZE

    hub.HubClient().download_plain_http(REPO_ID, FILENAME, COMMIT, tmp_path / "staging")

    assert hf_constants.HF_HUB_DISABLE_XET is entry_value
    assert hf_constants.DOWNLOAD_CHUNK_SIZE is default_chunk


@pytest.mark.parametrize("entry_value", [False, True], ids=["xet-on", "xet-off"])
def test_plain_http_retry_restores_the_xet_switch_when_the_transfer_raises(
    xet: XetHarness, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, entry_value: bool
) -> None:
    """The restore sits in a ``finally``: an exception inside the call leaves no switch flipped."""
    monkeypatch.setattr(hf_constants, "HF_HUB_DISABLE_XET", entry_value)
    seen_inside: list[bool] = []

    def failing_http_get(*args: Any, **kwargs: Any) -> None:
        seen_inside.append(hf_constants.HF_HUB_DISABLE_XET)
        raise _Boom

    monkeypatch.setattr(file_download, "http_get", failing_http_get)

    with pytest.raises(_Boom):
        hub.HubClient().download_plain_http(REPO_ID, FILENAME, COMMIT, tmp_path / "staging")

    assert seen_inside == [True]
    assert hf_constants.HF_HUB_DISABLE_XET is entry_value


def test_plain_http_retry_of_a_file_over_the_http_limit_names_that_file(
    xet: XetHarness, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Criterion 14: the client's too-large ``ValueError`` becomes a carrier naming the file."""
    monkeypatch.setattr(hf_constants, "MAX_HTTP_DOWNLOAD_SIZE", len(BODY) - 1)

    with pytest.raises(hub.PullHttpLimitError) as caught:
        hub.HubClient().download_plain_http(REPO_ID, FILENAME, COMMIT, tmp_path / "staging")

    assert caught.value.paths == (FILENAME,)
    assert not isinstance(caught.value, ValueError)
    assert hf_constants.HF_HUB_DISABLE_XET is False


def test_plain_http_retry_reports_its_bytes_to_the_progress_sink(
    xet: XetHarness, tmp_path: Path
) -> None:
    """Criterion 16's input: the retried file's bytes reach the meter."""
    sink = RecordingSink()

    hub.HubClient().download_plain_http(
        REPO_ID, FILENAME, COMMIT, tmp_path / "staging", progress=sink
    )

    assert sink.calls
    assert all(n > 0 for n in sink.calls)
    assert sum(sink.calls) == len(BODY)


def test_plain_http_retry_on_a_capped_client_keeps_the_caps_read_size(
    xet: XetHarness, tmp_path: Path
) -> None:
    """A capped pull retries reused bytes (checkpoint 2026-12-10): it must stay burst-safe.

    Spec 0028: the read size is the burst size the network sees, so a
    capped retry reads at the cap's ~100 ms chunk, never the client's
    10 MiB default.
    """
    default_chunk = hf_constants.DOWNLOAD_CHUNK_SIZE
    downloaded = _capped(SteppingClock()).download_plain_http(
        REPO_ID, FILENAME, COMMIT, tmp_path / "staging"
    )

    assert xet.xet_get == []
    assert xet.http_get == [(True, chunk_size_for(_max_rate().bytes_per_second))]
    assert hf_constants.DOWNLOAD_CHUNK_SIZE is default_chunk
    assert downloaded.read_bytes() == BODY


def test_uncapped_download_over_the_http_limit_with_xet_disabled_is_an_exit_2_message(
    xet: XetHarness, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Checkpoint answer 4: a user-input error naming ``HF_HUB_DISABLE_XET``, no traceback.

    Not ``PullHttpLimitError``: that carrier makes the CLI compose an
    uncapped follow-up command, and this pull was never capped.
    """
    monkeypatch.setattr(hf_constants, "HF_HUB_DISABLE_XET", True)
    monkeypatch.setattr(hf_constants, "MAX_HTTP_DOWNLOAD_SIZE", len(BODY) - 1)

    with pytest.raises(hub.PullUserError) as caught:
        hub.HubClient().download(REPO_ID, FILENAME, COMMIT, tmp_path / "staging")

    assert not isinstance(caught.value, hub.PullHttpLimitError)
    message = str(caught.value)
    assert "HF_HUB_DISABLE_XET" in message
    assert "--max-rate" not in message
    assert hf_constants.HF_HUB_DISABLE_XET is True
