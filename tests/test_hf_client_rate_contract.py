"""Download-cap wiring of ``HubClient`` (spec 0028, criteria 4, 5, 7, 8, 12).

``HubClient(max_rate=...)`` caps a download by taking the plain HTTP
path (``HF_HUB_DISABLE_XET``, read at call time), reading about 100 ms
of the cap per chunk (``DOWNLOAD_CHUNK_SIZE``), and pausing in
``update_transfer``. These tests replace the module-level
``hf_hub_download`` and record the call and the constants it would
read; the real-client half, which runs the installed client offline at
the 1.26.0 floor and the lock, is ``test_hf_client_rate_xet_contract.py``.
"""

from pathlib import Path
from typing import Any

import httpx
import pytest
from hf_offline_shapes import COMMIT, FILENAME, REPO_ID, RecordingSink
from huggingface_hub import constants as hf_constants
from huggingface_hub.utils.tqdm import tqdm as hf_tqdm
from throttle_shapes import FrozenClock, quiet_bar

import llm_preserver.hub as hub
from llm_preserver.hub import client as hub_client

RATE = 100 * 1024
TODAYS_CALL = {"repo_id": REPO_ID, "filename": FILENAME, "revision": COMMIT}


def _max_rate(bytes_per_second: int = RATE) -> Any:
    from llm_preserver.rate import MaxRate

    return MaxRate(bytes_per_second=bytes_per_second, text="100K")


def _capped(clock: FrozenClock) -> Any:
    return hub.HubClient(max_rate=_max_rate(), clock=clock.now, sleep=clock.sleep)


def _chunk_size_for(bytes_per_second: int) -> int:
    from llm_preserver.hub.http_path import chunk_size_for

    return chunk_size_for(bytes_per_second)


class _Planted:
    """A stand-in only an identity check can tell apart."""


def _record_downloads(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, raises: BaseException | None = None
) -> list[dict[str, Any]]:
    """Replace the client call; record its kwargs and the constants it would read."""
    calls: list[dict[str, Any]] = []

    def record_download(**kwargs: object) -> str:
        seen = (hf_constants.HF_HUB_DISABLE_XET, hf_constants.DOWNLOAD_CHUNK_SIZE)
        calls.append({**kwargs, "_seen": seen})
        if raises is not None:
            raise raises
        return str(tmp_path / FILENAME)

    monkeypatch.setattr(hub_client, "HfApi", lambda: object())
    monkeypatch.setattr(hub_client, "hf_hub_download", record_download)
    return calls


def _plant(monkeypatch: pytest.MonkeyPatch) -> tuple[object, object]:
    xet, chunk = _Planted(), _Planted()
    monkeypatch.setattr(hf_constants, "HF_HUB_DISABLE_XET", xet)
    monkeypatch.setattr(hf_constants, "DOWNLOAD_CHUNK_SIZE", chunk)
    return xet, chunk


def test_uncapped_download_makes_todays_exact_client_call_and_touches_no_constant(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Criterion 5: no cap, no ``tqdm_class``, and the client's constants untouched."""
    xet, chunk = _plant(monkeypatch)
    calls = _record_downloads(monkeypatch, tmp_path)

    hub.HubClient(max_rate=None).download(REPO_ID, FILENAME, COMMIT, tmp_path)

    assert calls == [{**TODAYS_CALL, "local_dir": tmp_path, "_seen": (xet, chunk)}]
    assert hf_constants.HF_HUB_DISABLE_XET is xet
    assert hf_constants.DOWNLOAD_CHUNK_SIZE is chunk


def test_uncapped_download_with_progress_passes_only_the_0026_bridge(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    xet, chunk = _plant(monkeypatch)
    calls = _record_downloads(monkeypatch, tmp_path)
    sink = RecordingSink()

    hub.HubClient(max_rate=None).download(REPO_ID, FILENAME, COMMIT, tmp_path, progress=sink)

    passed = dict(calls[0])
    cls = passed.pop("tqdm_class")
    assert passed == {**TODAYS_CALL, "local_dir": tmp_path, "_seen": (xet, chunk)}
    assert not issubclass(cls, hf_tqdm)
    quiet_bar(cls).update_transfer(RATE)
    assert sink.calls == [RATE]


def test_capped_download_disables_xet_and_sets_the_chunk_size_only_during_the_call(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Criteria 4 and 12, then the saved objects come back."""
    xet, chunk = _plant(monkeypatch)
    calls = _record_downloads(monkeypatch, tmp_path)

    _capped(FrozenClock()).download(REPO_ID, FILENAME, COMMIT, tmp_path)

    assert calls[0]["_seen"] == (True, _chunk_size_for(RATE))
    assert hf_constants.HF_HUB_DISABLE_XET is xet
    assert hf_constants.DOWNLOAD_CHUNK_SIZE is chunk


def test_capped_download_restores_the_constants_when_the_client_raises(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    xet, chunk = _plant(monkeypatch)
    _record_downloads(monkeypatch, tmp_path, raises=httpx.ConnectError("link down"))

    with pytest.raises(hub.PullEnvError):
        _capped(FrozenClock()).download(REPO_ID, FILENAME, COMMIT, tmp_path)

    assert hf_constants.HF_HUB_DISABLE_XET is xet
    assert hf_constants.DOWNLOAD_CHUNK_SIZE is chunk


def test_capped_download_without_progress_passes_a_throttling_client_bar(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Criterion 7: a ``tqdm_class`` is passed even without ``--progress``, and it throttles."""
    calls = _record_downloads(monkeypatch, tmp_path)
    clock = FrozenClock()

    _capped(clock).download(REPO_ID, FILENAME, COMMIT, tmp_path)

    cls = calls[0]["tqdm_class"]
    assert issubclass(cls, hf_tqdm)
    quiet_bar(cls).update_transfer(RATE)
    assert clock.slept == [1.0]


def test_capped_download_with_progress_passes_a_bar_that_reports_and_throttles(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = _record_downloads(monkeypatch, tmp_path)
    clock = FrozenClock()
    sink = RecordingSink()

    _capped(clock).download(REPO_ID, FILENAME, COMMIT, tmp_path, progress=sink)

    quiet_bar(calls[0]["tqdm_class"]).update_transfer(RATE)
    assert sink.calls == [RATE]
    assert clock.slept == [1.0]


def test_one_cap_spans_every_download_a_client_makes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The bucket is per client, so a new file does not reset the schedule."""
    calls = _record_downloads(monkeypatch, tmp_path)
    clock = FrozenClock()
    client = _capped(clock)

    for name in ("a.gguf", "b.gguf"):
        client.download(REPO_ID, name, COMMIT, tmp_path)
        quiet_bar(calls[-1]["tqdm_class"]).update_transfer(RATE)

    assert clock.slept == [1.0, 2.0]


def test_capped_download_lets_an_unrelated_value_error_through(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Only the client's too-large refusal becomes a user error; nothing else is hidden."""
    _record_downloads(monkeypatch, tmp_path, raises=ValueError("something else broke"))

    with pytest.raises(ValueError, match="something else broke"):
        _capped(FrozenClock()).download(REPO_ID, FILENAME, COMMIT, tmp_path)
