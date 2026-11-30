"""Unit tests for ``Throttle``, the fail-safe wrapper over the token bucket (spec 0028).

Criterion 8: the throttle can never fail a download. An exception from
the bucket (in practice, from its sleep) turns the throttle off for the
rest of its life and logs one WARNING with no traceback; a Ctrl-C in a
throttle sleep is still a Ctrl-C. The bar classes that call it are
tested in ``test_hub_throttled_bar.py``.
"""

import logging

import pytest
from throttle_shapes import EventBucket, InterruptingBucket, make_throttle

THROTTLED_LOGGER = "llm_preserver.hub.throttled_bar"


def _warnings(caplog: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    return [
        r for r in caplog.records if r.name == THROTTLED_LOGGER and r.levelno == logging.WARNING
    ]


def test_throttle_forwards_each_count_to_its_bucket() -> None:
    bucket = EventBucket()

    make_throttle(bucket).consume(5)

    assert bucket.events == [("throttle", 5)]


def test_a_failing_bucket_never_raises_out_of_the_throttle() -> None:
    """Criterion 8: the throttle can never fail a download."""
    assert make_throttle(EventBucket(fail=True)).consume(5) is None


def test_a_failing_bucket_turns_the_throttle_off_for_later_counts() -> None:
    """After one failure the download runs uncapped: the bucket is not asked again."""
    bucket = EventBucket(fail=True)
    throttle = make_throttle(bucket)

    for _ in range(3):
        throttle.consume(5)

    assert bucket.calls == 1


def test_a_sleep_failure_inside_a_real_bucket_drops_to_uncapped() -> None:
    """The realistic failure: ``TokenBucket`` propagates whatever its sleep raises."""
    from llm_preserver.token_bucket import TokenBucket

    sleeps: list[float] = []

    def broken_sleep(seconds: float) -> None:
        sleeps.append(seconds)
        raise OSError("sleep failed")

    throttle = make_throttle(TokenBucket(1000, clock=lambda: 0.0, sleep=broken_sleep))

    throttle.consume(1000)
    throttle.consume(1000)

    assert len(sleeps) == 1


def test_a_failing_throttle_warns_once_without_a_traceback(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Criterion 8: one WARNING per throttle, never a traceback on the user's screen."""
    caplog.set_level(logging.DEBUG, logger=THROTTLED_LOGGER)
    throttle = make_throttle(EventBucket(fail=True))

    for _ in range(3):
        throttle.consume(5)

    warnings = _warnings(caplog)
    assert len(warnings) == 1
    assert not warnings[0].exc_info
    assert "cap" in warnings[0].getMessage().lower()


def test_each_throttle_warns_for_its_own_failure(caplog: pytest.LogCaptureFixture) -> None:
    """The warn-once state belongs to the throttle, not the module."""
    caplog.set_level(logging.WARNING, logger=THROTTLED_LOGGER)

    make_throttle(EventBucket(fail=True)).consume(5)
    make_throttle(EventBucket(fail=True)).consume(5)

    assert len(_warnings(caplog)) == 2


def test_keyboard_interrupt_from_the_bucket_propagates_through_the_throttle() -> None:
    """Criterion 8: Ctrl-C during a throttle sleep is Ctrl-C, not a fallback."""
    with pytest.raises(KeyboardInterrupt):
        make_throttle(InterruptingBucket()).consume(5)
