"""Replacing a changed archived file, keeping the old copy (spec 0027).

The archive is payload-immutable: a file whose upstream content changed
stops the pull. This module holds the three ways out of that stop and
the one sanctioned way through it:

- A **weight** is a different model. No flag replaces it.
- A **doc** can be replaced with ``--refresh-docs`` (spec 0003).
- **Anything else** can be replaced with ``--replace PATTERN``.

A replacement never deletes. The archived copy moves aside to a dated
name (``supersede``), stays locked, and stays in the record as a
superseded entry. Weights are excluded *before* the doc check, so a
weight with a doc-like stem (``README.bin``) cannot be refreshed.

Classifying what is on disk at a replaceable conflict, crash recovery
included, lives in ``replace_resolve``.
"""

import fnmatch
from collections.abc import Sequence
from pathlib import Path

from llm_preserver import supersede
from llm_preserver.hub import (
    PullDocRefreshError,
    PullIntegrityError,
    PullReplaceableError,
    PullUserError,
    RepoFile,
)
from llm_preserver.selection import is_doc_file, is_weight_file


def matches_replace(hub_path: str, replace: Sequence[str]) -> bool:
    """Whether a hub path matches any ``--replace`` pattern.

    Args:
        hub_path: The file's path in the hub repo.
        replace: ``--replace`` patterns, matched case-sensitively with
            fnmatch, the same way ``--include`` matches.

    Returns:
        True when any pattern matches.
    """
    return any(fnmatch.fnmatchcase(hub_path, pattern) for pattern in replace)


def is_replaceable(hub_path: str, *, refresh_docs: bool, replace: Sequence[str]) -> bool:
    """Whether a changed file may be replaced in this pull.

    Weights never are; the check comes first so no doc rule reaches one.

    Args:
        hub_path: The changed file's path in the hub repo.
        refresh_docs: Whether ``--refresh-docs`` is in effect.
        replace: The ``--replace`` patterns in effect.

    Returns:
        True for a non-weight that is a doc under ``--refresh-docs`` or
        matches a ``--replace`` pattern.
    """
    if is_weight_file(hub_path):
        return False
    return (refresh_docs and is_doc_file(hub_path)) or matches_replace(hub_path, replace)


def require_replace_patterns_match(selected: Sequence[RepoFile], replace: Sequence[str]) -> None:
    """Refuse a ``--replace`` pattern that matches nothing in the selection.

    The same typo guard as ``remove --include``. A pattern that matches
    only unchanged files is fine: nothing is replaced.

    Args:
        selected: The files the selection picked.
        replace: The ``--replace`` patterns to check.

    Raises:
        PullUserError: Naming the first pattern that matches no selected file.
    """
    for pattern in replace:
        if not any(fnmatch.fnmatchcase(repo_file.path, pattern) for repo_file in selected):
            raise PullUserError(
                f"--replace pattern {pattern!r} matches no file in this pull's selection; "
                "patterns match hub paths, the same way --include does"
            )


def immutability_stop(
    target_rel: str, detail: str, hub_path: str, model_dir: Path, replace: Sequence[str]
) -> PullIntegrityError:
    """Build the payload-immutability hard stop, naming the way out.

    Four branches, each chosen once so class and wording can never
    disagree: a weight gets no way out; a file whose dated name could
    not fit gets no flag either, only the plain remove-then-pull route;
    a doc gets ``--refresh-docs`` (``PullDocRefreshError``, spec 0020);
    any other file gets ``--replace`` (``PullReplaceableError``).

    Args:
        target_rel: The conflicting file's archive-relative path.
        detail: What changed, as planning measured it.
        hub_path: The file's hub path, which picks the branch.
        model_dir: The model directory, named in the message.
        replace: The ``--replace`` patterns in effect; a weight one of
            them matched gets a clause saying the flag does not apply.

    Returns:
        The exception to raise: ``PullIntegrityError`` for a weight or an
        overlong name, ``PullDocRefreshError`` for a doc,
        ``PullReplaceableError`` otherwise.
    """
    # Name the directory: this stop can fire before anything has put the
    # model home on screen (spec 0020).
    prefix = f"{target_rel} (in {model_dir}) {detail}; the archive is payload-immutable — "
    if is_weight_file(hub_path):
        way_out = "a changed weight is a different model, and no flag replaces it"
        if matches_replace(hub_path, replace):
            way_out += " (--replace does not apply to weights)"
        return PullIntegrityError(prefix + way_out)
    if not supersede.dated_name_fits(target_rel):
        return PullIntegrityError(
            prefix + "its name is too long to keep a dated copy beside it (the filename "
            f"limit is {supersede.MAX_NAME_BYTES} bytes), so no flag can replace it; "
            "replacing it means removing the archived copy with remove --include, then "
            "pulling again"
        )
    if is_doc_file(hub_path):
        # Plan-wide, not file-scoped: the flag replaces every changed doc,
        # and this stop raises on the first (review round, 2026-08-17).
        return PullDocRefreshError(
            prefix + "re-run with --refresh-docs, which replaces every documentation file "
            "whose upstream content changed, not only this one; archived copies are kept "
            "under a dated name"
        )
    return PullReplaceableError(
        prefix + "re-run with --replace naming this file to replace it; the archived copy "
        "is kept under a dated name",
        hub_path=hub_path,
    )
