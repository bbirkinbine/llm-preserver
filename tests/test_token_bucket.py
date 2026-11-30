"""The ``--max-rate`` throttle: a GCRA virtual schedule (spec 0028).

``TokenBucket.consume(n)`` advances a virtual "next free" time by
``n / rate`` from ``max(clock(), next)`` and sleeps until it. The
``max`` is what stops idle time from banking burst credit, and the
``n <= 0`` guard is what stops a ranged-retry restart (a negative
``update_transfer``) from earning credit (criterion 6). Every test runs
on a fake clock; no real sleep happens anywhere in this file.

Expected red (test-first): ``llm_preserver.token_bucket`` does not
exist yet, so each test fails on its import. Imports are inside test
bodies so that is a per-test failure rather than a collection error.
"""

import random
from typing import TYPE_CHECKING

import pytest

if TYPE_CHECKING:
    from llm_preserver.token_bucket import TokenBucket

T0 = 1000.0


class FakeClock:
    """A clock whose ``sleep`` advances it (unless ``stalled``).

    ``stalled`` models a sleep that returns without time passing, which
    leaves the virtual schedule ahead of the clock: the only state in
    which a negative or zero consume could move the schedule visibly.
    """

    def __init__(self, start: float = T0, *, stalled: bool = False) -> None:
        self.now = start
        self.stalled = stalled
        self.sleeps: list[float] = []

    def clock(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        if not self.stalled:
            self.now += seconds

    def idle(self, seconds: float) -> None:
        self.now += seconds


def make_bucket(rate: int, fake: FakeClock) -> "TokenBucket":
    from llm_preserver.token_bucket import TokenBucket

    return TokenBucket(rate, clock=fake.clock, sleep=fake.sleep)


@pytest.mark.parametrize("rate", [0, -1, -1024])
def test_a_non_positive_rate_is_rejected(rate: int) -> None:
    from llm_preserver.token_bucket import TokenBucket

    fake = FakeClock()
    with pytest.raises(ValueError):
        TokenBucket(rate, clock=fake.clock, sleep=fake.sleep)


def test_one_consume_sleeps_its_share_of_a_second() -> None:
    fake = FakeClock()
    bucket = make_bucket(100, fake)

    bucket.consume(100)

    assert fake.sleeps == [pytest.approx(1.0)]
    assert fake.now == pytest.approx(T0 + 1.0)


def test_a_fractional_interval_is_not_rounded() -> None:
    fake = FakeClock()
    bucket = make_bucket(3, fake)

    bucket.consume(1)

    assert fake.sleeps == [pytest.approx(1 / 3)]


def test_consecutive_consumes_accumulate_on_the_schedule() -> None:
    fake = FakeClock()
    bucket = make_bucket(100, fake)

    for _ in range(4):
        bucket.consume(50)

    assert fake.now == pytest.approx(T0 + 2.0)


def test_the_first_consume_after_construction_gets_no_burst() -> None:
    # Time passing before the first consume is idle time like any other.
    fake = FakeClock()
    bucket = make_bucket(100, fake)
    fake.idle(3600.0)

    bucket.consume(100)

    assert fake.sleeps == [pytest.approx(1.0)]


def test_idle_time_builds_no_burst_credit() -> None:
    fake = FakeClock()
    bucket = make_bucket(100, fake)
    bucket.consume(100)
    fake.idle(3600.0)

    bucket.consume(500)

    assert fake.sleeps[-1] == pytest.approx(5.0)
    assert fake.now == pytest.approx(T0 + 1.0 + 3600.0 + 5.0)


def test_a_partial_idle_gap_is_only_partly_forgiven() -> None:
    # The schedule is 2 s ahead after a 200-byte consume at 100 B/s on a
    # stalled sleep; 0.5 s of real time passes, so the next 100 bytes
    # start from the schedule (T0 + 2), not from the clock.
    fake = FakeClock(stalled=True)
    bucket = make_bucket(100, fake)
    bucket.consume(200)
    fake.idle(0.5)

    bucket.consume(100)

    assert fake.sleeps[-1] == pytest.approx((T0 + 3.0) - (T0 + 0.5))


def test_a_sleep_is_requested_only_when_positive() -> None:
    fake = FakeClock()
    bucket = make_bucket(100, fake)

    bucket.consume(100)
    bucket.consume(0)

    assert fake.sleeps == [pytest.approx(1.0)]
    assert all(seconds > 0 for seconds in fake.sleeps)


@pytest.mark.parametrize("n", [0, -1, -4096])
def test_a_non_positive_consume_does_not_sleep(n: int) -> None:
    # Stalled clock: the schedule is ahead of the clock, so anything
    # that touched it (or computed a sleep from it) would show.
    fake = FakeClock(stalled=True)
    bucket = make_bucket(100, fake)
    bucket.consume(100)
    before = list(fake.sleeps)

    bucket.consume(n)

    assert fake.sleeps == before


@pytest.mark.parametrize("n", [0, -50, -100, -10_000])
def test_a_non_positive_consume_earns_no_credit(n: int) -> None:
    # A ranged-retry restart reports a negative count; the next positive
    # consume must sleep exactly as if that report never happened.
    def run(with_negative: bool) -> list[float]:
        fake = FakeClock(stalled=True)
        bucket = make_bucket(100, fake)
        bucket.consume(100)
        if with_negative:
            bucket.consume(n)
        bucket.consume(100)
        return fake.sleeps[-1:]

    assert run(with_negative=True) == pytest.approx(run(with_negative=False))
    assert run(with_negative=True) == [pytest.approx(2.0)]


@pytest.mark.parametrize(("elapsed", "expected_sleeps"), [(0.25, [0.75]), (1.0, []), (3.0, [])])
def test_the_sleep_is_measured_from_a_fresh_clock_read(
    elapsed: float, expected_sleeps: list[float]
) -> None:
    # Time that passes between scheduling and sleeping (the bridge's own
    # work) is deducted; a deadline already reached, exactly or past,
    # requests no sleep at all.
    from llm_preserver.token_bucket import TokenBucket

    reads = [T0, T0 + elapsed]  # later reads repeat the last value

    def clock() -> float:
        return reads.pop(0) if len(reads) > 1 else reads[0]

    sleeps: list[float] = []
    bucket = TokenBucket(100, clock=clock, sleep=sleeps.append)

    bucket.consume(100)

    assert sleeps == [pytest.approx(s) for s in expected_sleeps]


def test_keyboard_interrupt_during_a_sleep_propagates() -> None:
    from llm_preserver.token_bucket import TokenBucket

    def interrupted_sleep(seconds: float) -> None:
        raise KeyboardInterrupt

    bucket = TokenBucket(100, clock=lambda: T0, sleep=interrupted_sleep)

    with pytest.raises(KeyboardInterrupt):
        bucket.consume(100)


@pytest.mark.parametrize("seed", [0, 1, 2, 3, 28])
def test_throughput_never_exceeds_the_rate_plus_one_chunk(seed: int) -> None:
    rng = random.Random(seed)  # noqa: S311 - seeded test data, not crypto
    rate = 4096
    fake = FakeClock()
    bucket = make_bucket(rate, fake)
    handed_out = 0
    largest = 0
    total_idle = 0.0

    for _ in range(400):
        if rng.random() < 0.2:
            gap = rng.uniform(0.0, 10.0)
            fake.idle(gap)
            total_idle += gap
        n = rng.choice([rng.randint(1, 20_000), rng.randint(1, 512), 0, -rng.randint(1, 20_000)])
        if n > 0:
            largest = max(largest, n)
            handed_out += n
            # Bytes are read before the bridge reports them, so the
            # chunk counts as handed out at call time.
            assert handed_out <= rate * (fake.now - T0) + largest + 1e-6
        bucket.consume(n)
        # Once consume returns, the schedule has paid for every byte.
        assert handed_out <= rate * (fake.now - T0) + 1e-6

    # And the throttle does not over-throttle: no more time than the
    # bytes at the rate plus the idle gaps.
    assert fake.now - T0 <= handed_out / rate + total_idle + 1e-6
