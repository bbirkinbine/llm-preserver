"""Recording a ``sources sync`` outcome on its ``sources.json`` entry.

A successful sync stamps ``last_synced_at`` and clears any recorded
failure (spec 0031 criterion 9c). A failed one (spec 0034 criterion 1)
records ``last_sync_failure: {at, error, exit_code}``, where ``error``
is the repo's error text made safe to store: userinfo redacted, every
whitespace run (U+2028/U+2029 included) collapsed to one space, and cut
to :data:`MAX_FAILURE_TEXT` characters ending in ``...``. The text
comes partly from git's stderr, which carries what an untrusted server
sent.

Either write goes through :func:`update_sources` under the
``sources.json`` claim; one that cannot be written is returned for the
caller to report (``stamp_error`` for a success, ``record_error`` for a
failure), never raised.
"""

from collections.abc import Callable
from pathlib import Path

from llm_preserver.envelope import redact_userinfo
from llm_preserver.sources.add import find_entry
from llm_preserver.sources.errors import SourceError
from llm_preserver.sources.models import SourcesFile, SyncFailure, utc_now
from llm_preserver.sources.store import update_sources

MAX_FAILURE_TEXT = 500
"""The most characters of error text a recorded failure keeps."""
CUT_MARK = "..."


def failure_text(error: str) -> str:
    """``error`` as one redacted line of at most :data:`MAX_FAILURE_TEXT` characters.

    Args:
        error: The repo's error text as the envelope reports it.

    Returns:
        The text with userinfo redacted and whitespace collapsed; when
        longer than the cap, cut to exactly the cap, ending in ``...``.
    """
    # str.split() with no argument splits on every Unicode whitespace
    # character, U+2028 and U+2029 included.
    line = " ".join(redact_userinfo(error).split())
    if len(line) <= MAX_FAILURE_TEXT:
        return line
    return line[: MAX_FAILURE_TEXT - len(CUT_MARK)] + CUT_MARK


def record_sync(root: Path, key: str) -> SourceError | None:
    """Stamp ``key``'s ``last_synced_at`` and clear its recorded failure.

    Returns:
        Why the stamp could not be written, or None.
    """
    return _update(root, lambda current: _stamp(current, key))


def record_sync_failure(root: Path, key: str, error: str, exit_code: int) -> SourceError | None:
    """Record a failed sync of ``key`` as its ``last_sync_failure``.

    Args:
        root: The archive root.
        key: The repo's layout key.
        error: The repo's error text (stored through :func:`failure_text`).
        exit_code: The failure's exit code.

    Returns:
        Why the failure could not be written, or None.
    """
    failure = SyncFailure(at=utc_now(), error=failure_text(error), exit_code=exit_code)
    return _update(root, lambda current: _mark_failed(current, key, failure))


def _update(root: Path, change: Callable[[SourcesFile], None]) -> SourceError | None:
    try:
        update_sources(root, change)
    except SourceError as exc:
        return exc
    return None


def _stamp(current: SourcesFile, key: str) -> None:
    entry = find_entry(current, key)
    if entry is not None:
        entry.last_synced_at = utc_now()
        entry.last_sync_failure = None


def _mark_failed(current: SourcesFile, key: str, failure: SyncFailure) -> None:
    entry = find_entry(current, key)
    if entry is not None:
        entry.last_sync_failure = failure
