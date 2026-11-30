"""Shared shapes for the spec 0028 throttle tests.

Plain helpers, no fixtures, like ``hf_offline_shapes.py``. The builders
import the modules under test inside their bodies, so a missing module
fails each test on its own instead of breaking collection.
"""

from typing import Any

from hf_offline_shapes import HF_BAR_KWARGS


class EventBucket:
    """A duck-typed bucket that records counts into a shared event list, or fails."""

    def __init__(self, events: list[tuple[str, int]] | None = None, *, fail: bool = False) -> None:
        self.events = events if events is not None else []
        self.fail = fail
        self.calls = 0

    def consume(self, n: int) -> None:
        self.calls += 1
        if self.fail:
            raise RuntimeError("bucket failure")
        self.events.append(("throttle", n))


class InterruptingBucket:
    """A bucket whose sleep the human interrupted."""

    def consume(self, n: int) -> None:
        raise KeyboardInterrupt


class OrderedSink:
    """A ``TransferSink`` writing into the same event list as an ``EventBucket``."""

    def __init__(self, events: list[tuple[str, int]]) -> None:
        self.events = events

    def add_transfer_bytes(self, n: int) -> None:
        self.events.append(("sink", n))


class FrozenClock:
    """Time stands still; sleeps are only recorded, so bookings accumulate."""

    def __init__(self) -> None:
        self.slept: list[float] = []

    def now(self) -> float:
        return 0.0

    def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)


class SteppingClock:
    """Each sleep advances the clock by exactly its length; no real time passes."""

    def __init__(self) -> None:
        self.current = 0.0
        self.slept: list[float] = []

    def now(self) -> float:
        return self.current

    def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.current += seconds


# Any: the throttle and the bar classes are duck-typed at the client boundary
# (``update_transfer`` is found with ``getattr``), which is what the tests probe.
def make_throttle(bucket: object) -> Any:
    """A ``Throttle`` over ``bucket`` (a real ``TokenBucket`` or a duck-typed fake)."""
    from llm_preserver.hub.throttled_bar import Throttle

    return Throttle(bucket)


def real_throttle(rate: int, clock: FrozenClock | SteppingClock) -> Any:
    """A ``Throttle`` over a real ``TokenBucket`` driven by ``clock``."""
    from llm_preserver.token_bucket import TokenBucket

    return make_throttle(TokenBucket(rate, clock=clock.now, sleep=clock.sleep))


def bar_class(progress: object, throttle: object) -> Any:
    """The class ``download_bar_class`` picks for this sink and throttle."""
    from llm_preserver.hub.throttled_bar import download_bar_class

    return download_bar_class(progress, throttle)


def quiet_bar(cls: Any) -> Any:
    """An instance built with the client's keywords, kept off the terminal."""
    return cls(**{**HF_BAR_KWARGS, "disable": True})
