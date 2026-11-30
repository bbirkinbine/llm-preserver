"""A byte-rate limiter for the ``pull --max-rate`` cap (spec 0028).

A virtual schedule (GCRA): each ``consume(n)`` books ``n / rate``
seconds on a "next free" time and sleeps until the clock reaches it.
The booking starts from the later of now and the previous booking, so
idle time (hashing, prompts, gaps between files) builds no burst
credit. Bytes handed out by any time ``t`` therefore never exceed
``rate * (t - t0)`` plus the chunk in flight, which is the spec's
one-chunk tolerance.

The clock and the sleep are injected, so tests drive the bucket without
real time passing.
"""

from collections.abc import Callable


class TokenBucket:
    """Pace byte counts to at most ``rate`` bytes per second."""

    def __init__(
        self,
        rate: int,
        *,
        clock: Callable[[], float],
        sleep: Callable[[float], None],
    ) -> None:
        """Create a bucket.

        Args:
            rate: The cap in bytes per second; must be positive.
            clock: A monotonic clock in seconds.
            sleep: Blocks for the given number of seconds. An exception
                it raises (``KeyboardInterrupt``) propagates out of
                :meth:`consume`.

        Raises:
            ValueError: ``rate`` is not positive.
        """
        if rate <= 0:
            raise ValueError(f"rate must be positive, got {rate}")
        self._rate = rate
        self._clock = clock
        self._sleep = sleep
        self._next = float("-inf")

    def consume(self, n: int) -> None:
        """Account for ``n`` bytes, sleeping as long as the cap requires.

        Args:
            n: Bytes just received. Zero or negative (the client rolls a
                count back when a ranged retry restarts) is ignored, so a
                rollback earns no credit.
        """
        if n <= 0:
            return
        start = max(self._clock(), self._next)
        self._next = start + n / self._rate
        delay = self._next - self._clock()
        if delay > 0:
            self._sleep(delay)
