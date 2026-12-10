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

Spec 0030 adds the plain-HTTP retry after a SHA-256 mismatch. Further
facts, from the same two tags of ``file_download.py`` (retrieved
2026-12-10, Apache-2.0), hold at both:

- ``_download_to_tmp_and_move`` takes Xet only when
  ``xet_file_data is not None and is_xet_available()``, so turning
  ``HF_HUB_DISABLE_XET`` on for the call is enough to force plain HTTP.
- In local-dir mode, without ``force_download`` the client returns a
  local file whose etag matches, or copies the file from the global
  cache (``try_to_load_from_cache`` then ``shutil.copyfile``). A retry
  without ``force_download=True`` could hand back the same corrupt
  bytes and never touch the network.

``tests/test_hf_client_http_retry_contract.py`` pins these in CI.
"""

from collections.abc import Callable, Iterator
from contextlib import contextmanager

from huggingface_hub import constants

from llm_preserver.hub import client_versions
from llm_preserver.hub.errors import MAPPED_EXCEPTIONS, PullHttpLimitError, map_hub_exception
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
def xet_disabled() -> Iterator[None]:
    """Disable Xet for the duration of the block; nothing else changes.

    The value found on entry is restored on exit, also on an exception
    or Ctrl-C, so a user's own ``HF_HUB_DISABLE_XET=1`` survives.

    Yields:
        None.
    """
    saved_disable_xet = constants.HF_HUB_DISABLE_XET
    constants.HF_HUB_DISABLE_XET = True
    try:
        yield
    finally:
        constants.HF_HUB_DISABLE_XET = saved_disable_xet


@contextmanager
def plain_http_only(chunk_size: int) -> Iterator[None]:
    """Disable Xet and set the read size for the duration of the block.

    Both values found on entry are restored on exit, as in
    :func:`xet_disabled`.

    Args:
        chunk_size: The read size the client uses inside the block.

    Yields:
        None.
    """
    saved_chunk_size = constants.DOWNLOAD_CHUNK_SIZE
    constants.DOWNLOAD_CHUNK_SIZE = chunk_size
    try:
        with xet_disabled():
            yield
    finally:
        constants.DOWNLOAD_CHUNK_SIZE = saved_chunk_size


def is_http_size_refusal(exc: ValueError) -> bool:
    """Whether ``exc`` is the client's plain-HTTP size-limit refusal."""
    return _TOO_LARGE_MARKER in str(exc)


def _limit_text() -> str:
    limit = http_download_limit()
    return f"{limit / 10**9:g} GB ({limit / 2**30:.1f} GiB)"


def run_plain_http_retry(call: Callable[[], str], filename: str, chunk_size: int | None) -> str:
    """Run the spec 0030 plain-HTTP retry with Xet off.

    Uncapped, the client's own read size is kept. Capped, the read size
    is the cap's (``chunk_size``), as for any capped download: a capped
    pull retries bytes it reused from the cache or staging, and the read
    size is the burst size the network sees (spec 0028).

    Args:
        call: The ``hf_hub_download`` call, with ``force_download=True``.
        filename: The repo-relative file, for the refusal message.
        chunk_size: The cap's read size, or None when uncapped.

    Returns:
        What ``call`` returns: the downloaded file's local path.

    Raises:
        PullHttpLimitError: The file is over the client's plain-HTTP
            size limit, so no plain-HTTP retry is possible. The pull
            layer turns this into an integrity stop; the CLI never sees
            it.
        PullError: A transport failure the client wrapped in a bare
            ``ValueError``: with ``force_download=True`` a failed HEAD
            request becomes "Force download failed due to the above
            error." (at the floor and the lock alike), its cause the
            original exception. It maps as it would on a first attempt.
            Every other exception propagates unchanged.
    """
    try:
        if chunk_size is None:
            with xet_disabled():
                return call()
        with plain_http_only(chunk_size):
            return call()
    except ValueError as exc:
        if not is_http_size_refusal(exc):
            if isinstance(exc.__cause__, MAPPED_EXCEPTIONS):
                raise map_hub_exception(exc.__cause__) from exc
            raise
        raise PullHttpLimitError(
            f"{clean_text(filename)} is larger than the {_limit_text()} the plain HTTP "
            "download path can fetch, so the plain-HTTP fallback cannot retry it",
            paths=(filename,),
        ) from exc


def plain_http_refusal_message(filename: str) -> str:
    """The exit-2 message for an uncapped pull the client could not fetch.

    The client fetched a file over plain HTTP and it is over the size
    limit. The message names the cause the tool can establish, and claims
    nothing more: ``HF_HUB_DISABLE_XET`` set, ``hf-xet`` not installed,
    or neither — the hub served the file without Xet metadata, which the
    client does not tell the tool.

    Args:
        filename: The repo-relative file.

    Returns:
        The message, naming the cause and, where there is one, the way out.
    """
    if constants.HF_HUB_DISABLE_XET:
        reason = (
            "HF_HUB_DISABLE_XET is set, so the client downloads over plain HTTP; "
            "unset HF_HUB_DISABLE_XET to fetch it over Xet"
        )
    elif client_versions.hf_xet_version() is None:
        reason = (
            "hf-xet is not installed, so the client downloads over plain HTTP; "
            "install hf-xet to fetch it"
        )
    else:
        reason = "the hub served it without Xet metadata, so the client used plain HTTP"
    return (
        f"{clean_text(filename)} is larger than the {_limit_text()} the plain HTTP "
        f"download path can fetch: {reason}"
    )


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
        if not is_http_size_refusal(exc):
            raise
        raise PullHttpLimitError(
            f"{clean_text(filename)} is larger than the {_limit_text()} the plain HTTP "
            "download path can fetch, and --max-rate needs that path: pull this file "
            "without --max-rate (and with LLM_PRESERVER_MAX_RATE unset)",
            paths=(filename,),
        ) from exc
