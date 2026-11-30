"""Unit tests for the throttling ``tqdm_class`` (spec 0028, criteria 5, 6, 7, 8).

``download_bar_class(progress, throttle)`` picks the class a download
hands ``hf_hub_download``: nothing when uncapped without ``--progress``,
the spec 0026 bridge unchanged when uncapped with it, render-nothing
plus throttling when ``--progress`` owns the output (criterion 6), and
the client's own bar plus throttling when it does not (criterion 7).
``Throttle`` itself is tested in ``test_hub_throttle.py``.

The rendering tests drive the installed ``http_get`` offline through
``hf_offline_shapes``; ``TQDM_POSITION=-1`` is the client's own switch
for forcing its bar on off a TTY (``utils/tqdm.py`` ``is_tqdm_disabled``,
1.33.0 and the 1.26.0 floor).
"""

import importlib
import io
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import tqdm.auto
from hf_offline_shapes import (
    COMMIT,
    FILENAME,
    HF_BAR_KWARGS,
    PINNED_ENDPOINT,
    REPO_ID,
    FakeResolveEndpoint,
    RecordingSink,
    install_offline_hub,
)
from huggingface_hub.utils.tqdm import tqdm as hf_tqdm
from throttle_shapes import (
    EventBucket,
    FrozenClock,
    InterruptingBucket,
    OrderedSink,
    bar_class,
    make_throttle,
    quiet_bar,
    real_throttle,
)


def test_no_sink_and_no_throttle_builds_no_class() -> None:
    """Criterion 5: an uncapped pull without ``--progress`` passes no ``tqdm_class``."""
    assert bar_class(None, None) is None


def test_sink_without_throttle_is_the_0026_render_nothing_bridge() -> None:
    sink = RecordingSink()
    cls = bar_class(sink, None)

    bar = cls(**HF_BAR_KWARGS)
    bar.update_transfer(9)

    assert issubclass(cls, tqdm.auto.tqdm)
    assert not issubclass(cls, hf_tqdm)
    assert bar.disable is True
    assert sink.calls == [9]


def test_sink_and_throttle_builds_a_class_that_renders_nothing() -> None:
    """Criterion 6: with ``--progress`` the plain lines stay the only progress shown."""
    cls = bar_class(RecordingSink(), make_throttle(EventBucket()))

    assert not issubclass(cls, hf_tqdm)
    assert cls(**HF_BAR_KWARGS).disable is True


def test_sink_and_throttle_forward_to_the_sink_before_throttling() -> None:
    """The meter sees bytes before the pause, so progress lines track the capped rate."""
    events: list[tuple[str, int]] = []
    bar = quiet_bar(bar_class(OrderedSink(events), make_throttle(EventBucket(events))))

    bar.update_transfer(7)

    assert events == [("sink", 7), ("throttle", 7)]


def test_sink_and_throttle_still_throttle_when_the_sink_fails() -> None:
    """A broken meter must not lift the cap."""
    bucket = EventBucket()
    bar = quiet_bar(bar_class(RecordingSink(fail=True), make_throttle(bucket)))

    bar.update_transfer(7)

    assert bucket.events == [("throttle", 7)]


def test_a_ranged_restart_reaches_the_sink_but_earns_no_burst_credit() -> None:
    """Criterion 6: ``update_transfer(-n)`` rolls the meter back without refunding the bucket."""
    clock = FrozenClock()
    sink = RecordingSink()
    bar = quiet_bar(bar_class(sink, real_throttle(1000, clock)))

    bar.update_transfer(1000)
    bar.update_transfer(-1000)
    bar.update_transfer(1000)

    assert sink.calls == [1000, -1000, 1000]
    assert clock.slept == [1.0, 2.0]


def test_throttle_without_sink_subclasses_the_clients_own_bar() -> None:
    """Criterion 7: the client's disable signals and TTY detection still apply."""
    assert issubclass(bar_class(None, make_throttle(EventBucket())), hf_tqdm)


def test_throttle_without_sink_throttles_every_transfer_count() -> None:
    bucket = EventBucket()

    quiet_bar(bar_class(None, make_throttle(bucket))).update_transfer(7)

    assert bucket.events == [("throttle", 7)]


@pytest.fixture(params=["with-sink", "without-sink"])
def progress(request: pytest.FixtureRequest) -> RecordingSink | None:
    """Both throttling shapes: ``--progress`` on and off."""
    return RecordingSink() if request.param == "with-sink" else None


def test_throttling_classes_accept_every_keyword_the_client_passes(
    progress: RecordingSink | None,
) -> None:
    """Including one a future release adds; vanilla tqdm would reject it."""
    assert quiet_bar(bar_class(progress, make_throttle(EventBucket()))) is not None


def test_a_rendering_capped_bar_accepts_a_keyword_a_future_release_adds() -> None:
    """tqdm checks keywords only when the bar renders; a disabled bar returns early.

    So the keyword filter is reachable only with ``disable=False``, the
    terminal case criterion 7 exists for.
    """
    screen = io.StringIO()
    cls = bar_class(None, make_throttle(EventBucket()))

    bar = cls(**{**HF_BAR_KWARGS, "disable": False, "file": screen})
    bar.update(10)
    bar.close()

    assert FILENAME in screen.getvalue()


def test_throttling_classes_accept_the_xet_postfix_call(progress: RecordingSink | None) -> None:
    bar = quiet_bar(bar_class(progress, make_throttle(EventBucket())))

    bar.set_transfer_postfix_str("1.0MB/s", refresh=False)


def test_throttling_classes_never_raise_when_the_bucket_fails(
    progress: RecordingSink | None,
) -> None:
    bar = quiet_bar(bar_class(progress, make_throttle(EventBucket(fail=True))))

    assert bar.update_transfer(7) is None


def test_ctrl_c_in_the_bucket_propagates_through_update_transfer(
    progress: RecordingSink | None,
) -> None:
    bar = quiet_bar(bar_class(progress, make_throttle(InterruptingBucket())))

    with pytest.raises(KeyboardInterrupt):
        bar.update_transfer(7)


def _real_http_get(tmp_path: Path, cls: Any) -> None:
    from huggingface_hub import file_download

    url = f"{PINNED_ENDPOINT}/{REPO_ID}/resolve/{COMMIT}/{FILENAME}"
    with (tmp_path / "out.bin").open("wb") as out:
        file_download.http_get(
            url, out, expected_size=4096, displayed_filename="probe.gguf", tqdm_class=cls
        )


@pytest.fixture
def forced_bars(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Real ``http_get`` offline, with the client's bars forced on off a TTY."""
    # ``huggingface_hub.utils.tqdm`` names the class; the module holds the disable state.
    hf_tqdm_module = importlib.import_module("huggingface_hub.utils.tqdm")
    monkeypatch.setenv("TQDM_POSITION", "-1")
    monkeypatch.setattr(hf_tqdm_module, "HF_HUB_DISABLE_PROGRESS_BARS", None)
    monkeypatch.setattr(hf_tqdm_module, "progress_bar_states", {})
    with install_offline_hub(tmp_path, monkeypatch, FakeResolveEndpoint(b"\x5a" * 4096)):
        yield


def test_capped_pull_without_progress_renders_the_bar_an_uncapped_pull_renders(
    forced_bars: None, tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """Criterion 7: ``--max-rate`` alone must not make a TTY pull silent for hours."""
    _real_http_get(tmp_path, None)
    uncapped = capfd.readouterr().err
    _real_http_get(tmp_path, bar_class(None, make_throttle(EventBucket())))
    capped = capfd.readouterr().err

    assert "probe.gguf" in uncapped
    assert "100%" in uncapped
    assert "probe.gguf" in capped
    assert "100%" in capped


def test_capped_pull_with_progress_renders_nothing_through_the_real_client(
    forced_bars: None, tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """Criterion 6: even with the client's bars forced on, ``--progress`` owns the output."""
    _real_http_get(tmp_path, bar_class(RecordingSink(), make_throttle(EventBucket())))

    captured = capfd.readouterr()
    assert (captured.out, captured.err) == ("", "")
