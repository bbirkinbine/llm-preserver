"""Shared CLI handling of ``<creator>/<model>`` arguments.

Extracted from the verify command (spec 0009) when ``remove``
(spec 0010) needed the same id validation and the same
unknown-model self-correction: exit 2 is the user-input domain, and
the archived-ids listing lets a typo self-correct without a separate
``status`` round-trip. Each check comes as a :class:`ReadStop`, which
``verify`` renders as text or JSON (spec 0041); ``remove``, which has no
``--json``, uses the two wrappers that print it.
"""

from collections.abc import Sequence
from pathlib import Path

import typer

from llm_preserver.archive import inventory
from llm_preserver.cli.read_result import ReadStop
from llm_preserver.layout import split_repo_id
from llm_preserver.produced.ids import produced_ids


def check_model_id(model: str) -> None:
    """Validate an ``<owner>/<repo>`` argument before any path use.

    Delegates the rule to ``layout.split_repo_id`` — one validator for
    the whole tool — and maps its ``ValueError`` into this command's
    fault domain.

    Args:
        model: The user-supplied repo id.

    Raises:
        ReadStop: Exit 1 when the id does not match the strict component
            pattern — nothing outside ``models/`` must ever be
            addressable from user input.
    """
    try:
        split_repo_id(model)
    except ValueError as exc:
        raise ReadStop(str(exc)) from exc


def unknown_model(path_arg: Path, model: str) -> ReadStop:
    """The stop for a model id that matches no model directory: exit 2.

    Names the archive's model ids so a typo self-corrects without a
    separate ``status`` round-trip (spec 0009). The JSON list holds the
    produced ids too, which ``--repo`` also accepts.

    Args:
        path_arg: The archive root, for the message.
        model: The id that matched nothing.

    Returns:
        The :class:`ReadStop` for the caller to raise.
    """
    ids = [summary.model_id for summary in inventory(path_arg)]
    try:
        produced = [str(produced_id) for produced_id in produced_ids(path_arg)]
    except OSError:
        # An unreadable @ directory must not hide that the id is unknown.
        produced = []
    return _unknown(
        path_arg,
        model,
        ids,
        subject="model directory",
        header="archived models:",
        known_ids=ids + produced,
    )


def unknown_staging_model(path_arg: Path, model: str, staging_ids: Sequence[str]) -> ReadStop:
    """The stop for a ``--staging`` id matching no leftover: exit 2.

    Under ``verify --staging`` the id namespace is the staging tree, not
    ``models/`` (a first-ever interrupted pull has no model directory at
    all — spec 0012). Lists the leftover ids present so the same
    self-correction works over the staging namespace.

    Args:
        path_arg: The archive root, for the message.
        model: The id that matched no staging leftover.
        staging_ids: The ``<creator>/<model>`` ids present in
            ``.staging/``.

    Returns:
        The :class:`ReadStop` for the caller to raise.
    """
    return _unknown(
        path_arg,
        model,
        staging_ids,
        subject="staging leftovers",
        header="abandoned downloads in .staging/:",
        known_ids=staging_ids,
    )


def _unknown(
    path_arg: Path,
    model: str,
    ids: Sequence[str],
    *,
    subject: str,
    header: str,
    known_ids: Sequence[str],
) -> ReadStop:
    """Exit 2 for an unknown id, listing the ids that do exist.

    ``subject`` names what was not found and ``header`` labels the listed
    alternatives, so ``models/`` and ``.staging/`` callers share one shape
    over different namespaces.
    """
    return ReadStop(
        f"no {subject} for {model} in {path_arg}",
        exit_code=2,
        lines=[header, *(f"  {model_id}" for model_id in ids)] if ids else [],
        data={"known_ids": list(known_ids)},
    )


def split_model_id(model: str) -> None:
    """:func:`check_model_id` for a command without ``--json``: prints the stop.

    Raises:
        typer.Exit: Exit 1 for a malformed id.
    """
    try:
        check_model_id(model)
    except ReadStop as stop:
        raise stop.to_exit() from stop


def reject_unknown_model(path_arg: Path, model: str) -> typer.Exit:
    """:func:`unknown_model`, printed; returns the ``typer.Exit`` to raise."""
    return unknown_model(path_arg, model).to_exit()
