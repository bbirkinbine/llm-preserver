"""What ``pull_model``'s seams record for ``run_pull``'s handlers.

Extracted from ``flow`` (spec 0029, pass 0) at the file-size cap. The
seams fire inside ``pull_model``; what they record is read after it
returns (the final line) or from an exception handler (the Ctrl-C
resume line), so the state lives on one object bound before the try.
"""

from collections.abc import Callable
from dataclasses import dataclass

import typer

from llm_preserver.cli.pull_exec.http_limit import defer_or_refuse
from llm_preserver.cli.pull_exec.plumbing import log_max_rate_active
from llm_preserver.cli.pull_exec.progress_ticker import ProgressTicker
from llm_preserver.pull_prepare import PullPreparation
from llm_preserver.rate import MaxRate, RateSource


@dataclass
class PullCallbacks:
    """The ``pull_model`` seams of one ``run_pull``, and what they recorded.

    Attributes:
        compose_hint: Builds the resume command from the pull's final
            shape; returns None when the repo id failed hint validation.
        emit_hint: Print the hint at transfer start (spec 0007): owed
            only to interactively shaped pulls.
        rate_cap: The ``--max-rate`` cap and its source, or None.
        ticker: The ``--progress`` ticker to arm at transfer start, or None.
        hint: The composed resume command, once the transfer started.
        no_op: The pull moved no bytes and wrote no record (spec 0014).
        metadata_only: The passed metadata was recorded, no files pulled.
        scope_recorded: The whole-repo scope was recorded, no files pulled
            (spec 0041).
        prep: The pull's preparation, once planning finished; its
            ``deferred`` files drive the spec 0029 end lines.
    """

    compose_hint: Callable[[], str | None]
    emit_hint: bool
    rate_cap: tuple[MaxRate, RateSource] | None
    ticker: ProgressTicker | None
    hint: str | None = None
    no_op: bool = False
    metadata_only: bool = False
    scope_recorded: bool = False
    prep: PullPreparation | None = None

    def on_planned(self, prep: PullPreparation) -> None:
        """Keep the preparation; warn about deferred files or refuse (spec 0029).

        Args:
            prep: The pull's preparation, before the disk preflight and
                any confirmation.

        Raises:
            PullHttpLimitError: Deferral left no weight to fetch.
        """
        self.prep = prep
        defer_or_refuse(prep)

    @property
    def deferred_count(self) -> int:
        """How many files this pull deferred over the plain-HTTP limit."""
        return 0 if self.prep is None else len(self.prep.deferred)

    def on_transfer_start(self, resolved_model: str) -> None:
        """Compose (and maybe print) the resume hint, then arm the ticker.

        Runs after every confirmation, before the first byte
        (``pull_model``'s ``on_transfer_start`` seam). The scrollback
        print is owed only to interactively shaped pulls (a user-typed
        shape is in shell history), but the hint is captured on EVERY
        pull: Ctrl-C always ends with the continue line (live-use
        adjudication 2026-07-13: a resumed pull's second interrupt
        printed nothing, and silence read as a miss). None means the
        repo id failed hint validation; no hint beats a booby-trapped
        one, and the pull itself proceeds.

        Args:
            resolved_model: The model the pull resolved to; unused here,
                part of the seam's signature.
        """
        del resolved_model
        self.hint = self.compose_hint()
        if self.hint is not None and self.emit_hint:
            typer.echo(self.hint)
        if self.rate_cap is not None:
            log_max_rate_active(self.rate_cap)
        if self.ticker is not None:
            # After the hint and every prompt: nothing prints while a
            # human is answering a question.
            self.ticker.arm()

    def mark_no_op(self) -> None:
        """Record that the pull had nothing to download (spec 0014)."""
        self.no_op = True

    def mark_metadata_only(self) -> None:
        """Record that the pull wrote metadata without a transfer."""
        self.metadata_only = True

    def mark_scope_recorded(self) -> None:
        """Record that the pull wrote the whole-repo scope without a transfer."""
        self.scope_recorded = True
