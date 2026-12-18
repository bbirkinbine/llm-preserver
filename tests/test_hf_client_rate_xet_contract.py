"""Download-cap contract against the real Hugging Face client (spec 0028).

``HF_HUB_DISABLE_XET`` and ``DOWNLOAD_CHUNK_SIZE`` are read by the
client at call time (``utils/_runtime.py`` ``is_xet_available``,
``file_download.py`` ``_download_to_tmp_and_move`` and ``http_get``;
1.33.0 and the 1.26.0 floor), and its too-large refusal is a plain
``ValueError``. A release could move any of them, so these tests drive
the installed client offline through ``hf_offline_shapes`` and run in
the compatibility matrix at the floor and the lock.

The fake endpoint advertises the file as Xet-backed (``X-Xet-Hash`` and
``X-Xet-Refresh-Route`` on its answers, parsed by
``parse_xet_file_data_from_response``), and a control test proves an
uncapped client then reaches ``xet_get``. Without that control, "never
called ``xet_get``" would also pass for a fake that never offered Xet.
hf_xet itself needs the network, so its spy raises instead of
transferring; the live canary covers a real capped Xet-backed file. One
test below does run hf_xet, offline: the wording of a failed write, which
the tool recognizes by text (issue #104).
"""

import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from hf_offline_shapes import (
    COMMIT,
    FILENAME,
    REPO_ID,
    FakeResolveEndpoint,
    RecordingSink,
    install_offline_hub,
)
from huggingface_hub import constants as hf_constants
from huggingface_hub import file_download
from throttle_shapes import SteppingClock

import llm_preserver.hub as hub
from llm_preserver.hub.untyped_errors import map_untyped_error

RATE = 100 * 1024
# Criterion 12 (amended): 100 ms of a 100 KiB/s cap is a 10 KiB read, so
# this body is 31 reads (30 full, one of 100 bytes); one read at the
# client's 10 MiB default, four at the first draft's one-second rule.
CAPPED_CHUNK = 10 * 1024
CAPPED_READS = 31
BODY = b"\x5a" * (3 * RATE + 100)


def _max_rate() -> Any:
    from llm_preserver.rate import MaxRate

    return MaxRate(bytes_per_second=RATE, text="100K")


def _capped(clock: SteppingClock) -> Any:
    return hub.HubClient(max_rate=_max_rate(), clock=clock.now, sleep=clock.sleep)


class _XetEndpoint(FakeResolveEndpoint):
    """The fake hub, with the file advertised as stored on Xet."""

    def __call__(self, request: httpx.Request) -> httpx.Response:
        response = super().__call__(request)
        response.headers[hf_constants.HUGGINGFACE_HEADER_X_XET_HASH] = "a" * 64
        response.headers[hf_constants.HUGGINGFACE_HEADER_X_XET_REFRESH_ROUTE] = (
            f"/api/models/{REPO_ID}/xet-read-token/{COMMIT}"
        )
        return response


class _XetReached(Exception):
    """Raised by the ``xet_get`` spy; outside every mapped exception family."""


@pytest.fixture
def xet_hub(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[dict[str, list[Any]]]:
    """The real client offline, Xet enabled, both transfer functions spied on."""
    pytest.importorskip("hf_xet")
    seen: dict[str, list[Any]] = {"http_get": [], "xet_get": []}
    real_http_get = file_download.http_get

    def spy_http_get(*args: Any, **kwargs: Any) -> None:
        seen["http_get"].append((hf_constants.HF_HUB_DISABLE_XET, hf_constants.DOWNLOAD_CHUNK_SIZE))
        real_http_get(*args, **kwargs)

    def spy_xet_get(**kwargs: object) -> None:
        seen["xet_get"].append(kwargs)
        raise _XetReached

    with install_offline_hub(tmp_path, monkeypatch, _XetEndpoint(BODY)):
        monkeypatch.setattr(hf_constants, "HF_HUB_DISABLE_XET", False)
        monkeypatch.setattr(file_download, "http_get", spy_http_get)
        monkeypatch.setattr(file_download, "xet_get", spy_xet_get)
        yield seen


def test_control_the_fake_file_takes_the_xet_path_when_uncapped(
    xet_hub: dict[str, list[Any]], tmp_path: Path
) -> None:
    """Without this, the capped test below would pass on a fake that never offered Xet."""
    with pytest.raises(_XetReached):
        hub.HubClient(max_rate=None).download(REPO_ID, FILENAME, COMMIT, tmp_path / "staging")

    assert len(xet_hub["xet_get"]) == 1
    assert xet_hub["http_get"] == []


def test_capped_download_of_a_xet_file_takes_plain_http_and_never_xet_get(
    xet_hub: dict[str, list[Any]], tmp_path: Path
) -> None:
    """Criterion 4: the path is proven by spies, then the switch is back off."""
    downloaded = _capped(SteppingClock()).download(REPO_ID, FILENAME, COMMIT, tmp_path / "staging")

    assert xet_hub["xet_get"] == []
    assert len(xet_hub["http_get"]) == 1
    assert downloaded.read_bytes() == BODY
    assert hf_constants.HF_HUB_DISABLE_XET is False


def test_capped_real_download_reads_100_ms_of_the_cap_per_chunk(
    xet_hub: dict[str, list[Any]], tmp_path: Path
) -> None:
    """Criterion 12 (amended): ``http_get`` reads 100 ms of the cap, and every byte is paced."""
    original_chunk = hf_constants.DOWNLOAD_CHUNK_SIZE
    clock = SteppingClock()
    sink = RecordingSink()

    _capped(clock).download(REPO_ID, FILENAME, COMMIT, tmp_path / "staging", progress=sink)

    assert xet_hub["http_get"] == [(True, CAPPED_CHUNK)]
    assert hf_constants.DOWNLOAD_CHUNK_SIZE is original_chunk
    assert len(sink.calls) == CAPPED_READS
    assert sum(sink.calls) == len(BODY)
    assert sum(clock.slept) == pytest.approx(len(BODY) / RATE)


def test_capped_file_over_the_plain_http_limit_is_a_clean_user_error(
    xet_hub: dict[str, list[Any]], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Criterion 11: the client's too-large ``ValueError`` becomes exit 2, naming the file."""
    monkeypatch.setattr(hf_constants, "MAX_HTTP_DOWNLOAD_SIZE", len(BODY) - 1)

    with pytest.raises(hub.PullUserError) as caught:
        _capped(SteppingClock()).download(REPO_ID, FILENAME, COMMIT, tmp_path / "staging")

    message = str(caught.value)
    assert FILENAME in message
    assert "--max-rate" in message
    assert not isinstance(caught.value, ValueError)
    assert hf_constants.HF_HUB_DISABLE_XET is False


def test_ctrl_c_in_a_throttle_sleep_propagates_and_restores_the_constants(
    xet_hub: dict[str, list[Any]], tmp_path: Path
) -> None:
    """Criterion 8: a KeyboardInterrupt from the sleep seam is not mapped or swallowed."""
    original_chunk = hf_constants.DOWNLOAD_CHUNK_SIZE

    def interrupted(seconds: float) -> None:
        raise KeyboardInterrupt

    client = hub.HubClient(max_rate=_max_rate(), clock=lambda: 0.0, sleep=interrupted)

    with pytest.raises(KeyboardInterrupt):
        client.download(REPO_ID, FILENAME, COMMIT, tmp_path / "staging")

    assert hf_constants.HF_HUB_DISABLE_XET is False
    assert hf_constants.DOWNLOAD_CHUNK_SIZE is original_chunk


def test_rate_contracts_run_in_the_client_compatibility_matrix() -> None:
    """The floor and the lock must both run these, or a moved constant fails nobody."""
    workflow = (
        Path(__file__).resolve().parents[1]
        / ".github"
        / "workflows"
        / "hf-client-compatibility.yml"
    ).read_text(encoding="utf-8")

    for name in (
        "tests/test_hf_client_rate_contract.py",
        "tests/test_hf_client_rate_xet_contract.py",
        "tests/test_hub_http_path.py",
        "tests/test_hub_throttled_bar.py",
        "tests/test_hf_rate_timing.py",
        "tests/test_hf_rate_burst.py",
        "test_hf_live_canary.py::test_live_capped_xet_file_downloads_over_plain_http",
    ):
        assert name in workflow


def test_the_installed_hf_xet_still_words_a_failed_write_as_the_tool_expects(
    tmp_path: Path,
) -> None:
    """Issue #104: the tool recognizes a failed Xet write by hf_xet's text.

    Offline: the write fails before any request, because the staged
    file's parent is a regular file. A reworded message would turn the
    mapped stop back into a traceback.
    """
    hf_xet = pytest.importorskip("hf_xet")
    from huggingface_hub.utils._xet import get_xet_session

    not_a_directory = tmp_path / "file"
    not_a_directory.write_bytes(b"")

    with (
        pytest.raises(RuntimeError) as caught,
        get_xet_session().new_file_download_group(
            endpoint="http://127.0.0.1:9",
            token="",
            token_expiry_unix_secs=int(time.time()) + 9999,
        ) as group,
    ):
        group.start_download_file(hf_xet.XetFileInfo("a" * 64, 100), str(not_a_directory / "x"))

    mapped = map_untyped_error(caught.value, "x", not_a_directory)
    assert isinstance(mapped, hub.PullEnvError)
    assert "could not write to the staging directory" in str(mapped)
