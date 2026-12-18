"""Client failures that arrive as a bare built-in exception.

``hub.errors`` maps by typed class and status code. Two failures of an
uncapped ``hf_hub_download`` have no type of their own, so this module
recognises them by the client's text and leaves everything else alone:

- the plain-HTTP size refusal, a ``ValueError`` (spec 0030 checkpoint 4);
- an ``hf_xet`` task failure, a ``RuntimeError`` (issue #104).

hf_xet provenance: huggingface/xet-core tag v1.8.2 (Apache-2.0),
retrieved 2026-12-18 from
https://raw.githubusercontent.com/huggingface/xet-core/v1.8.2/xet_pkg/src/error.rs
and ``xet_data/src/file_reconstruction/error.rs`` at the same tag.
``XetError`` becomes a Python exception carrying its Display text; the
variants in ``_XET_PREFIXES`` become ``RuntimeError``. The typed ones
(``OSError`` subclasses) are already in ``MAPPED_EXCEPTIONS``, but a
failed download reaches Python as ``TaskError``, whatever its cause:
captured live with hf_xet 1.8.2 on 2026-12-18, a full disk and a volume
detached mid-download both raised ``RuntimeError("Task error: File
reconstruction error: IO Error: ...")``.
"""

from pathlib import Path

from llm_preserver.hub.errors import PullEnvError, PullError, PullUserError
from llm_preserver.hub.http_path import is_http_size_refusal, plain_http_refusal_message
from llm_preserver.render import clean_text

_XET_PREFIXES = (
    "Task error: ",
    "Previous task error: ",
    "Internal error: ",
    "Data integrity error: ",
)
"""Display prefixes of the failures ``XetError`` raises as ``RuntimeError``.

Four more variants also become ``RuntimeError`` and propagate on purpose:
``Operation cancelled``, ``User cancelled``, ``Already completed`` and ``Wrong
runtime mode`` describe a misuse of the session, not a failed download."""

_XET_WRITE_FAILURES = ("Internal Writer Error: ", "File reconstruction error: IO Error: ")
"""``FileReconstructionError`` variants that mean the staged file could not be
written: the writer thread is gone (its own OS error already lost), or the
write's OS error itself. A network failure reads ``CAS Client Error`` instead."""


def map_untyped_error(
    exc: ValueError | RuntimeError, filename: str, dest_dir: Path
) -> PullError | None:
    """Map a bare client exception, or say it is not one this tool knows.

    Args:
        exc: What an uncapped ``hf_hub_download`` raised.
        filename: The repo-relative file being fetched.
        dest_dir: The staging directory it was being written to.

    Returns:
        The fault-domain error to raise in its place, or None when the
        text matches no known client failure; the caller then re-raises
        ``exc``, so an unrelated bug is never hidden.
    """
    if isinstance(exc, ValueError):
        return (
            PullUserError(plain_http_refusal_message(filename))
            if is_http_size_refusal(exc)
            else None
        )
    if not str(exc).startswith(_XET_PREFIXES):
        return None
    name = clean_text(filename, single_line=True)
    detail = clean_text(str(exc), single_line=True)
    if any(marker in detail for marker in _XET_WRITE_FAILURES):
        staging = clean_text(str(dest_dir), single_line=True)
        return PullEnvError(
            f"the Xet download of {name} could not write to the staging directory "
            f"{staging}: {detail}; check that the archive's storage is reachable and "
            "writable and has free space, then rerun the pull (a network share that "
            "stalls or reconnects is a common cause)"
        )
    return PullEnvError(
        f"the Xet download of {name} failed: {detail}; rerun the pull, and if it fails "
        "again set HF_HUB_DISABLE_XET=1 to download over plain HTTP (50 GB per file at most)"
    )
