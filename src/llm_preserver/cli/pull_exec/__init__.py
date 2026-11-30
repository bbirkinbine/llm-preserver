"""Shared pull-execution core for the pull and discover commands.

Split into a package when the resume-command hint (spec 0007) pushed
the module past the file-size cap: ``plumbing`` (client seam, logging,
fault-domain exits), ``prompts`` (confirmations, file picking), and
``flow`` (``run_pull``). The public surface is unchanged — import from
``llm_preserver.cli.pull_exec`` as before.
"""

from .confirmations import confirm_or_stop
from .flow import run_pull
from .plumbing import (
    MAX_RATE_HELP,
    PULL_FAULT_DOMAINS,
    exit_for_pull_error,
    log_max_rate_active,
    log_underlying_failure,
    make_hub_client,
    resolve_max_rate_or_exit,
    setup_logging,
)
from .prompts import prompt_for_selection

__all__ = [
    "MAX_RATE_HELP",
    "PULL_FAULT_DOMAINS",
    "confirm_or_stop",
    "exit_for_pull_error",
    "log_max_rate_active",
    "log_underlying_failure",
    "make_hub_client",
    "prompt_for_selection",
    "resolve_max_rate_or_exit",
    "run_pull",
    "setup_logging",
]
