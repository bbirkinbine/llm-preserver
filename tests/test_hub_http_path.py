"""Unit tests for the capped download's plain-HTTP override (spec 0028).

``hub/http_path.py`` owns two client constants for the length of one
capped download: ``HF_HUB_DISABLE_XET`` (criterion 4: every file takes
the plain HTTP path, whose read loop the throttle can pause) and
``DOWNLOAD_CHUNK_SIZE`` (criterion 12, as amended in the review round:
about 100 ms of the cap per read, ``bps // 10``, clamped to 8 KiB..1 MiB;
the read size is the burst size the network sees). Both are read by the client at call
time, so the override must put back exactly what it found, on every
exit. The real-client proof lives in ``test_hf_client_rate_contract.py``.

Imports of the module under test sit inside each test, so a missing
module fails each test on its own rather than the whole collection.
"""

from collections.abc import Callable

import pytest
from huggingface_hub import constants as hf_constants

KIB = 1024
MIB = 1024 * 1024


class _Planted:
    """A truthy stand-in that only an identity check can tell apart."""


def _chunk_size_for(bytes_per_second: int) -> int:
    from llm_preserver.hub.http_path import chunk_size_for

    return chunk_size_for(bytes_per_second)


def _override(chunk_size: int) -> object:
    from llm_preserver.hub.http_path import plain_http_only

    return plain_http_only(chunk_size)


def _plant(monkeypatch: pytest.MonkeyPatch) -> tuple[object, object]:
    xet, chunk = _Planted(), _Planted()
    monkeypatch.setattr(hf_constants, "HF_HUB_DISABLE_XET", xet)
    monkeypatch.setattr(hf_constants, "DOWNLOAD_CHUNK_SIZE", chunk)
    return xet, chunk


@pytest.mark.parametrize(
    ("bytes_per_second", "expected"),
    [
        (1, 8 * KIB),
        (64 * KIB, 8 * KIB),  # the 64K floor reads the 8 KiB minimum
        (80 * KIB - 1, 8 * KIB),
        (80 * KIB, 8 * KIB),  # 81920 // 10 == 8192: the clamp and the rule meet
        (80 * KIB + 10, 8 * KIB + 1),
        (MIB, MIB // 10),  # 104857: one tenth, rounded down
        (5 * MIB, MIB // 2),
        (10 * MIB, MIB),
        (10 * MIB + 10, MIB),
        (20 * MIB, MIB),
        (1024**3, MIB),
    ],
)
def test_chunk_size_is_100_ms_of_the_cap_clamped_to_8k_and_1m(
    bytes_per_second: int, expected: int
) -> None:
    """Criterion 12 (amended): about 100 ms of the cap per read, never outside 8 KiB..1 MiB."""
    assert _chunk_size_for(bytes_per_second) == expected


def test_the_chunk_bounds_are_8k_and_1m() -> None:
    """The named bounds match the amended criterion, not the first draft's 64 KiB..10 MiB."""
    from llm_preserver.hub.http_path import MAX_CHUNK_SIZE, MIN_CHUNK_SIZE

    assert (MIN_CHUNK_SIZE, MAX_CHUNK_SIZE) == (8 * KIB, MIB)


def test_inside_the_override_xet_is_disabled(monkeypatch: pytest.MonkeyPatch) -> None:
    """Criterion 4: the client's Xet switch reads True for the capped download."""
    monkeypatch.setattr(hf_constants, "HF_HUB_DISABLE_XET", False)

    with _override(256 * KIB):
        assert hf_constants.HF_HUB_DISABLE_XET is True


def test_inside_the_override_the_client_reads_the_given_chunk_size(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Criterion 12: ``http_get`` reads ``DOWNLOAD_CHUNK_SIZE`` at call time."""
    monkeypatch.setattr(hf_constants, "DOWNLOAD_CHUNK_SIZE", 10 * MIB)

    with _override(256 * KIB):
        assert hf_constants.DOWNLOAD_CHUNK_SIZE == 256 * KIB


def test_inside_the_override_the_client_reports_xet_unavailable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The override reaches the client's own Xet gate, not just the constant.

    ``is_xet_available`` (``utils/_runtime.py``, 1.33.0 and the 1.26.0
    floor) reads the module attribute at call time; a release that
    caches it would make the override a no-op.
    """
    pytest.importorskip("hf_xet")
    from huggingface_hub.utils._runtime import is_xet_available

    monkeypatch.setattr(hf_constants, "HF_HUB_DISABLE_XET", False)
    assert is_xet_available() is True

    with _override(256 * KIB):
        assert is_xet_available() is False


def test_on_exit_both_constants_are_the_objects_found_on_entry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The saved values come back, not assumed defaults."""
    xet, chunk = _plant(monkeypatch)

    with _override(256 * KIB):
        pass

    assert hf_constants.HF_HUB_DISABLE_XET is xet
    assert hf_constants.DOWNLOAD_CHUNK_SIZE is chunk


def test_a_disable_xet_already_true_stays_true_after_exit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A user who exported ``HF_HUB_DISABLE_XET=1`` keeps it after a capped download."""
    monkeypatch.setattr(hf_constants, "HF_HUB_DISABLE_XET", True)

    with _override(256 * KIB):
        pass

    assert hf_constants.HF_HUB_DISABLE_XET is True


def _raise_runtime_error() -> None:
    raise RuntimeError("download failed")


def _raise_keyboard_interrupt() -> None:
    raise KeyboardInterrupt


@pytest.mark.parametrize(
    ("raiser", "expected"),
    [(_raise_runtime_error, RuntimeError), (_raise_keyboard_interrupt, KeyboardInterrupt)],
    ids=["exception", "keyboard-interrupt"],
)
def test_constants_are_restored_when_the_download_raises(
    monkeypatch: pytest.MonkeyPatch,
    raiser: Callable[[], None],
    expected: type[BaseException],
) -> None:
    """Criterion 8: a failed or interrupted download must not leave Xet off for the process."""
    xet, chunk = _plant(monkeypatch)

    with pytest.raises(expected), _override(256 * KIB):
        raiser()

    assert hf_constants.HF_HUB_DISABLE_XET is xet
    assert hf_constants.DOWNLOAD_CHUNK_SIZE is chunk
