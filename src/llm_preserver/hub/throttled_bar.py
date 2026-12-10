"""Progress-bar classes that enforce the ``pull --max-rate`` cap (spec 0028).

The client drives the ``tqdm_class`` it is given and calls
``update_transfer(n)`` once per network chunk, inside its plain-HTTP
read loop (see ``hub/progress_bridge.py`` for the provenance). A bar
that pauses there slows the read itself. :func:`download_bar_class`
picks the class for a download from two independent inputs:

- a ``TransferSink`` (``--progress``, spec 0026), and
- a :class:`Throttle` (a cap is set).

With a sink, the bar renders nothing, as 0026 requires. Without one, a
capped bar is the client's own ``huggingface_hub.utils.tqdm`` plus one
method, so a terminal still shows the bar an uncapped pull shows
(criterion 7).

External-reference provenance — huggingface_hub v1.33.0 and the v1.26.0
floor, Apache-2.0, retrieved 2026-11-29 from
https://raw.githubusercontent.com/huggingface/huggingface_hub/v1.33.0/src/huggingface_hub/utils/tqdm.py
(and the same path at v1.26.0): ``_create_progress_bar`` builds a
subclass of the client's ``tqdm`` as ``cls(disable=is_tqdm_disabled(...),
name=..., **kwargs)``, the default bar's TTY and disable handling, and
any other class as ``cls(**kwargs)``. ``tests/test_hub_throttled_bar.py``
renders the subclass through the real client, so a change fails CI.
"""

import inspect
import logging
from collections.abc import Callable
from typing import NoReturn, Protocol

import tqdm.std
from huggingface_hub.utils.tqdm import tqdm as hf_tqdm

from llm_preserver.hub.progress_bridge import transfer_tqdm_class
from llm_preserver.hub.types import TransferSink
from llm_preserver.rate import MaxRate
from llm_preserver.token_bucket import TokenBucket

logger = logging.getLogger(__name__)

# The keywords tqdm itself accepts. tqdm.auto's class is tqdm_asyncio,
# whose own __init__ is (iterable, *args, **kwargs), so the list must
# come from tqdm.std or desc/total/unit are filtered out.
_TQDM_KEYWORDS = frozenset(inspect.signature(tqdm.std.tqdm.__init__).parameters) - {"self"}


class _Bucket(Protocol):
    def consume(self, n: int) -> None: ...


class Throttle:
    """A cap that can never fail a download.

    If the bucket raises, the throttle turns itself off for the rest of
    the pull and logs one WARNING: an uncapped download beats a failed
    one (criterion 8). ``KeyboardInterrupt`` is not an ``Exception`` and
    propagates, so Ctrl-C during a pause behaves like Ctrl-C during a
    transfer.
    """

    def __init__(self, bucket: _Bucket) -> None:
        """Wrap ``bucket``.

        Args:
            bucket: Paces byte counts; a ``TokenBucket`` in production.
        """
        self._bucket = bucket
        self._off = False

    def consume(self, n: int) -> None:
        """Pace ``n`` network bytes, or do nothing once the cap has failed.

        Args:
            n: Bytes just received; the bucket ignores non-positive counts.
        """
        if self._off:
            return
        try:
            self._bucket.consume(n)
        except Exception as exc:
            self._off = True
            logger.warning(
                "download cap stopped working (%s: %s); continuing uncapped for the rest "
                "of this pull",
                type(exc).__name__,
                exc,
            )


def make_throttle(
    max_rate: MaxRate | None,
    *,
    clock: Callable[[], float],
    sleep: Callable[[float], None],
) -> Throttle | None:
    """The cap for one client: a :class:`Throttle` over a ``TokenBucket``.

    Args:
        max_rate: The cap, or None for an uncapped client.
        clock: Monotonic clock in seconds.
        sleep: Blocks for the given number of seconds.

    Returns:
        The throttle, or None when ``max_rate`` is None.
    """
    if max_rate is None:
        return None
    return Throttle(TokenBucket(max_rate.bytes_per_second, clock=clock, sleep=sleep))


class _SinkThenThrottle:
    """A ``TransferSink`` that reports to the meter, then paces."""

    def __init__(self, sink: TransferSink, throttle: Throttle) -> None:
        self._sink = sink
        self._throttle = throttle

    def add_transfer_bytes(self, n: int) -> None:
        # A broken meter must not lift the cap.
        try:
            self._sink.add_transfer_bytes(n)
        except Exception:
            logger.debug("progress sink failed; byte count dropped", exc_info=True)
        self._throttle.consume(n)


def _throttled_client_bar(throttle: Throttle) -> type[hf_tqdm]:
    class _ThrottledBar(hf_tqdm):
        # The client passes tqdm's keyword set, which differs by code
        # path and release; drop any tqdm itself would reject.
        def __init__(self, *args: object, **kwargs: object) -> None:
            kept = {k: v for k, v in kwargs.items() if k in _TQDM_KEYWORDS or k == "name"}
            super().__init__(*args, **kept)  # type: ignore[no-untyped-call]

        def update_transfer(self, n: int) -> None:
            throttle.consume(n)

        def set_transfer_postfix_str(self, s: str, refresh: bool = False) -> None:
            self.set_postfix_str(s, refresh=refresh)

    return _ThrottledBar


def download_bar_class(
    progress: TransferSink | None, throttle: Throttle | None
) -> "type[tqdm.std.tqdm[NoReturn]] | None":
    """The ``tqdm_class`` for one download.

    Args:
        progress: The ``--progress`` sink, or None.
        throttle: The cap, or None when uncapped.

    Returns:
        None (the client's default bar) when both are None; otherwise a
        class that reports to ``progress`` and/or paces to ``throttle``.
    """
    if throttle is None:
        return None if progress is None else transfer_tqdm_class(progress)
    if progress is None:
        return _throttled_client_bar(throttle)
    return transfer_tqdm_class(_SinkThenThrottle(progress, throttle))
