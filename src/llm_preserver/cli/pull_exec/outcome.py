"""The final line of a pull, and the progress summary just above it.

Extracted from ``flow`` (spec 0028, pass 0) at the file-size cap. The
final line distinguishes the three ways a pull can succeed: bytes moved
(the pull-success line), nothing new to pull (spec 0014 — scripts and
scrollback key on the success line, so a no-op must not print it), and
metadata recorded without a transfer.
"""

import logging
from pathlib import Path

import typer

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
    meter: PullProgress | None,
) -> None:
    """Print the progress summary (when owed) and the pull's final line.

    Args:
        repo_id: Exact hub repo id the pull targeted.
        model_dir: The model directory ``pull_model`` returned.
        no_op: The pull moved no bytes and wrote no record (spec 0014).
        metadata_only: The repo was already archived and only the
            passed metadata was recorded.
        meter: The ``--progress`` meter (spec 0026), or None when the
            flag was off. A summary prints only once bytes could move.
    """
    if metadata_only:
        final = f"{repo_id} was already archived; recorded the metadata you passed, no files pulled"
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
