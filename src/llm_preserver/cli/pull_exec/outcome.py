"""The final line of a pull, and the progress summary just above it.

Extracted from ``flow`` (spec 0028, pass 0) at the file-size cap. The
final line distinguishes the ways a pull can succeed: bytes moved
(the pull-success line), nothing new to pull (spec 0014 — scripts and
scrollback key on the success line, so a no-op must not print it), and
metadata or the whole-repo scope (spec 0041) recorded without a transfer.
"""

import logging
from collections.abc import Callable
from pathlib import Path

import typer

from llm_preserver.cli.pull_exec.callbacks import PullCallbacks
from llm_preserver.cli.pull_exec.http_limit import echo_deferred_end_lines, follow_up_commit
from llm_preserver.cli.pull_exec.progress_ticker import log_progress_line
from llm_preserver.pull_progress import PullProgress, render_summary
from llm_preserver.render import clean_text

logger = logging.getLogger(__name__)


def echo_pull_outcome(
    repo_id: str,
    model_dir: Path,
    *,
    no_op: bool,
    metadata_only: bool,
    scope_recorded: bool,
    meter: PullProgress | None,
    deferred: int = 0,
) -> None:
    """Print the progress summary (when owed) and the pull's final line.

    Args:
        repo_id: Exact hub repo id the pull targeted.
        model_dir: The model directory ``pull_model`` returned.
        no_op: The pull moved no bytes and wrote no record (spec 0014).
        metadata_only: The repo was already archived and only the
            passed metadata was recorded.
        scope_recorded: The repo was already archived and is now recorded
            as a whole-repo pull (spec 0041). Never with deferred files.
        meter: The ``--progress`` meter (spec 0026), or None when the
            flag was off. A summary prints only once bytes could move.
        deferred: Files a capped pull left out (spec 0029). A no-op with
            deferred files must not claim the repo is archived.
    """
    if metadata_only and deferred:
        files = "1 deferred file is" if deferred == 1 else f"{deferred} deferred files are"
        final = (
            f"{repo_id}: recorded the metadata you passed, no files pulled; "
            f"{files} not archived yet"
        )
    elif scope_recorded:
        recorded = (
            "recorded the metadata you passed and marked it as a whole-repo pull"
            if metadata_only
            else "recorded it as a whole-repo pull"
        )
        final = f"{repo_id} was already archived; {recorded}, no files pulled"
    elif metadata_only:
        final = f"{repo_id} was already archived; recorded the metadata you passed, no files pulled"
    elif no_op and deferred:
        files = "1 deferred file is" if deferred == 1 else f"{deferred} deferred files are"
        final = (
            f"{repo_id} has nothing to pull under the cap; {files} not archived yet in {model_dir}"
        )
    elif no_op:
        final = f"{repo_id} is already archived in {model_dir}; nothing new to pull"
    else:
        final = f"pulled {repo_id} into {model_dir}"
    if meter is not None and meter.started:
        # Criterion 6: a summary that cannot be written costs the pull
        # nothing; the archive is already complete.
        try:
            log_progress_line(render_summary(meter.snapshot()))
        except Exception:
            logger.debug("progress summary not written", exc_info=True)
    typer.echo(clean_text(final, single_line=True))


def echo_deferred_follow_up(
    callbacks: PullCallbacks,
    *,
    rerun: Callable[[], str | None],
    uncapped: Callable[[str | None], str | None],
) -> None:
    """Print spec 0029's end lines after the final line, when files were deferred.

    Reached only on success. A capped re-run after a no-op or a
    metadata-only run would be another no-op, so it is offered only when
    bytes moved.

    Args:
        callbacks: What the pull's seams recorded; ``prep.deferred``
            decides whether anything prints.
        rerun: Composes the capped re-run line.
        uncapped: Composes the same pull without the cap, pinned to the
            commit it is given (``follow_up_commit``).
    """
    prep = callbacks.prep
    if prep is None or not prep.deferred:
        return
    moved = not (callbacks.no_op or callbacks.metadata_only)
    echo_deferred_end_lines(
        prep,
        rerun_hint=rerun() if moved else None,
        uncapped_hint=uncapped(follow_up_commit(prep, moved=moved)),
    )
