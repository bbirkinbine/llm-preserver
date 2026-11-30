"""Force the client's plain HTTP download path while a cap is set (spec 0028).

The Xet client has no bandwidth setting, and its progress arrives from
Rust callbacks where a pause does not slow the transfer. The plain HTTP
path reports each chunk from inside its read loop, so a pause there
stops the read and the server slows to match. A capped download
therefore disables Xet for the length of the call, and shrinks the read
size to about 100 ms of the cap (criterion 12). The read size is the
burst size the network sees: each pause reopens the TCP window by one
whole chunk, so the sender runs at line rate until that chunk is in.
At one-second reads a 1 MiB/s cap measured 11.7x the cap for about
200 ms and then sat idle; the client's default 10 MiB read is worse.

External-reference provenance — huggingface_hub v1.33.0 and the v1.26.0
support floor (spec 0022), Apache-2.0, retrieved 2026-11-29 from
https://raw.githubusercontent.com/huggingface/huggingface_hub/v1.33.0/src/huggingface_hub/file_download.py
https://raw.githubusercontent.com/huggingface/huggingface_hub/v1.33.0/src/huggingface_hub/utils/_runtime.py
https://raw.githubusercontent.com/huggingface/huggingface_hub/v1.33.0/src/huggingface_hub/constants.py
and the same paths at v1.26.0; the facts below hold at both tags:

- ``constants.HF_HUB_DISABLE_XET`` is parsed from the environment at
  import, then read as a module attribute at call time by
  ``is_xet_available()`` and ``_download_to_tmp_and_move``.
- ``http_get`` reads ``constants.DOWNLOAD_CHUNK_SIZE`` at call time for
  ``response.iter_bytes(chunk_size=...)``.
- ``http_get`` raises a plain ``ValueError`` ("The file is too large to
  be downloaded using the regular download method") for a file larger
  than ``constants.MAX_HTTP_DOWNLOAD_SIZE``.

``tests/test_hf_client_rate_xet_contract.py`` drives the real client at
the floor and the lock, so a release that moves any of these fails CI.
"""

from collections.abc import Callable, Iterator
from contextlib import contextmanager

from huggingface_hub import constants

from llm_preserver.hub.errors import PullHttpLimitError
from llm_preserver.render import clean_text

MIN_CHUNK_SIZE = 8 * 1024
MAX_CHUNK_SIZE = 1024 * 1024

_TOO_LARGE_MARKER = "too large to be downloaded"


def http_download_limit() -> int:
    """The client's plain-HTTP size limit in bytes, read at call time."""
    return constants.MAX_HTTP_DOWNLOAD_SIZE


def exceeds_http_limit(size: int | None) -> bool:
    """Whether a file of ``size`` bytes is one the plain HTTP path refuses.

    The client refuses ``expected_size > MAX_HTTP_DOWNLOAD_SIZE``, so a
    file at exactly the limit is fetchable. An undeclared size is never
    over: there is nothing to compare, and the transfer-time stop still
    catches it.

    Args:
        size: The hub-declared size, or None when the hub declared none.

    Returns:
        True only for a declared size strictly over the limit.
    """
    return size is not None and size > http_download_limit()


def chunk_size_for(bytes_per_second: int) -> int:
    """The client read size for a cap: about 100 ms of it, clamped.

    Short reads keep the bursts the network sees short, since each
    pause reopens the TCP window by one whole chunk.

    Args:
        bytes_per_second: The cap.

    Returns:
        ``bytes_per_second // 10`` clamped to 8 KiB..1 MiB. The lower
        bound keeps per-read overhead small at the 64 KiB/s floor; the
        upper bound keeps a fast cap's bursts to a tenth of the
        client's own 10 MiB default.
    """
    return max(MIN_CHUNK_SIZE, min(bytes_per_second // 10, MAX_CHUNK_SIZE))


@contextmanager
def plain_http_only(chunk_size: int) -> Iterator[None]:
    """Disable Xet and set the read size for the duration of the block.

    The values found on entry are restored on exit, also on an exception
    or Ctrl-C, so a user's own ``HF_HUB_DISABLE_XET=1`` survives.

    Args:
        chunk_size: The read size the client uses inside the block.

    Yields:
        None.
    """
    saved_disable_xet = constants.HF_HUB_DISABLE_XET
    saved_chunk_size = constants.DOWNLOAD_CHUNK_SIZE
    constants.HF_HUB_DISABLE_XET = True
    constants.DOWNLOAD_CHUNK_SIZE = chunk_size
    try:
        yield
    finally:
        constants.HF_HUB_DISABLE_XET = saved_disable_xet
        constants.DOWNLOAD_CHUNK_SIZE = saved_chunk_size


def run_capped(call: Callable[[], str], filename: str, chunk_size: int) -> str:
    """Run one client download inside :func:`plain_http_only`.

    Args:
        call: The ``hf_hub_download`` call, with its ``tqdm_class`` set.
        filename: The repo-relative file, for the refusal message.
        chunk_size: The read size for the call.

    Returns:
        What ``call`` returns: the downloaded file's local path.

    Raises:
        PullHttpLimitError: The file is over the client's plain-HTTP
            size limit, which the cap cannot avoid (criterion 11); it
            carries ``filename`` so the CLI can compose the uncapped
            recovery command. Every other exception propagates unchanged
            for the caller to map.
    """
    try:
        with plain_http_only(chunk_size):
            return call()
    except ValueError as exc:
        if _TOO_LARGE_MARKER not in str(exc):
            raise
        limit = http_download_limit()
        raise PullHttpLimitError(
            f"{clean_text(filename)} is larger than the {limit / 10**9:g} GB "
            f"({limit / 2**30:.1f} GiB) the plain HTTP "
            "download path can fetch, and --max-rate needs that path: pull this file "
            "without --max-rate (and with LLM_PRESERVER_MAX_RATE unset)",
            paths=(filename,),
        ) from exc
