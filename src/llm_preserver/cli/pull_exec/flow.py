"""The shared pull-execution flow: interactive listing, plan, or pull.

Extracted from ``pull_cmd`` (spec 0006): the ``discover`` handoff must
land in exactly the pull flow the ``pull`` command runs — same
interactive listing, confirmations, dry-run branch, and fault-domain
exit mapping — so that flow lives once, parameterized with an
optional pre-fetched ``RepoInfo`` (one metadata call per pull, spec
0003).
"""

import contextlib
import signal
from collections.abc import Sequence
from pathlib import Path

import typer

from llm_preserver.archive import ArchiveError
from llm_preserver.archive_status import picker_status
from llm_preserver.cli.app import fail
from llm_preserver.cli.pull_exec.callbacks import PullCallbacks
from llm_preserver.cli.pull_exec.confirmations import confirm_or_stop
from llm_preserver.cli.pull_exec.error_hints import echo_recovery_hints
from llm_preserver.cli.pull_exec.outcome import echo_deferred_follow_up, echo_pull_outcome
from llm_preserver.cli.pull_exec.plan_run import run_plan
from llm_preserver.cli.pull_exec.plumbing import exit_for_pull_error
from llm_preserver.cli.pull_exec.progress_ticker import ProgressTicker
from llm_preserver.cli.pull_exec.prompts import prompt_for_selection
from llm_preserver.cli.pull_exec.termination import Terminated, unwind_on_termination
from llm_preserver.cli.resume_hint import (
    RERUN_CAPPED_LEAD_IN,
    RESUME_HINT_LEAD_IN,
    compose_resume_hint,
    compose_uncapped_rerun,
)
from llm_preserver.hub import HubClientProtocol, PullError, RepoInfo
from llm_preserver.layout import UnmigratedArchiveError
from llm_preserver.pull import pull_model
from llm_preserver.pull_decline import PullDeclined
from llm_preserver.pull_progress import PullProgress
from llm_preserver.rate import MaxRate, RateSource
from llm_preserver.render import clean_text
from llm_preserver.revision import fetch_repo_info, revision_line


def run_pull(
    path: Path,
    repo_id: str,
    client: HubClientProtocol,
    *,
    include: list[str],
    select_all: bool = False,
    roles: tuple[str, ...] = (),
    base_model: str | None = None,
    refresh_docs: bool = False,
    replace: Sequence[str] = (),
    plan: bool = False,
    yes: bool = False,
    repo_info: RepoInfo | None = None,
    resume_hint: bool = False,
    hf_logging: bool = False,
    revision: str | None = None,
    progress: bool = False,
    rate_cap: tuple[MaxRate, RateSource] | None = None,
) -> None:
    """Run the pull flow: interactive listing, plan or pull, exit mapping.

    Args:
        path: An initialized archive root (caller has verified it).
        repo_id: Exact hub repo id to pull from.
        client: The hub seam (real client or a test double).
        include: fnmatch patterns; empty (without ``select_all``)
            triggers the interactive file listing.
        select_all: Whole-tree snapshot mode (``--whole-repo``).
        roles: Roles to assign at pull time.
        base_model: Curator-asserted lineage for the record.
        refresh_docs: Replace changed upstream doc files.
        replace: ``--replace`` patterns (spec 0027).
        plan: Dry run (spec 0005) — report and exit, write nothing.
        yes: Auto-accept the size confirmation.
        repo_info: Pre-fetched metadata (the discover handoff) — spec
            0003's one metadata call per pull; None fetches here.
        resume_hint: Force the resume-command hint's transfer-start
            print (spec 0007). The discover handoff passes True; a
            direct pull earns that print only when the interactive
            file listing shaped it — a user-typed shape is already in
            shell history. Ctrl-C prints the hint regardless: an
            interrupted transfer always ends with the continue line.
        hf_logging: Whether --hf-logging is in effect this run; the
            composed hint replays it (spec 0008 — the stalled-transfer
            scenario the hint serves is the one the flag exists for).
        revision: The ``--revision`` branch, tag, or commit (spec 0024);
            None reads the default branch exactly as before. Never set
            together with ``repo_info`` — discover has no revision.
        progress: ``--progress`` (spec 0026): a meter feeds a ticker that
            logs a plain line every 30 s once bytes can move, and a
            summary line after a pull that transferred. Composed
            commands replay the flag. False changes nothing.
        rate_cap: The ``--max-rate`` cap and its source (spec 0028), or
            None. The caller built ``client`` with it; here it earns one
            INFO line at transfer start, refuses at planning a file over
            the plain-HTTP limit, and rides every composed command as
            ``--max-rate <text>``. None changes nothing.

    Raises:
        typer.Exit: The fault-domain exit for any pull failure; exit
            130 when Ctrl-C interrupts the transfer (143 / 129 for
            SIGTERM / SIGHUP, spec 0025); or **exit 0** when
            the human declines at a prompt (spec 0021), which prints
            one plain line and is the only non-failure exit raised
            from inside the try.
    """
    # Spec 0007: a hint is owed whenever the pull's shape was assembled
    # interactively; hint holds the printed line for the Ctrl-C repeat.
    emit_hint = resume_hint or (not select_all and not include)
    # Bound before the try, not inside it. This is not a bug fix — as
    # the first statement in the body it was always bound by the time
    # anything could raise — but the doc-refresh recovery line (spec
    # 0020) reads it from the handler, and a name the handler depends on
    # should not sit in the block it is recovering from, one inserted
    # line away from being unbound.
    patterns = list(include)
    # Spec 0024: the commit a --revision resolved to, read by the
    # doc-refresh handler — bound before the try for the same reason as
    # patterns. None whenever no --revision was given, which keeps every
    # composed command byte-identical to the pre-0024 shape.
    resolved_revision: str | None = None
    # Spec 0026: bound before the try for the same reason — the summary
    # after the block reads meter. Both constructors are pure (a lock
    # and an Event); the ticker thread starts only when armed. A dry run
    # moves no bytes, so it gets neither.
    meter = PullProgress() if progress and not plan else None
    ticker = ProgressTicker(meter) if meter is not None else None
    max_rate = None if rate_cap is None else rate_cap[0].text

    def compose_hint(lead_in: str = RESUME_HINT_LEAD_IN) -> str | None:
        # Late-bound: reads patterns and resolved_revision as they stand
        # at transfer start, after the listing and the revision resolve.
        return compose_resume_hint(
            repo_id,
            path,
            include=patterns,
            select_all=select_all,
            roles=roles,
            base_model=base_model,
            refresh_docs=refresh_docs,
            replace=replace,
            hf_logging=hf_logging,
            progress=progress,
            revision=resolved_revision,
            max_rate=max_rate,
            lead_in=lead_in,
        )

    def compose_uncapped(commit: str | None) -> str | None:
        # Spec 0029's follow-up: this pull's own shape without the cap,
        # pinned to the commit the archived files are recorded at.
        return compose_uncapped_rerun(
            repo_id,
            path,
            include=patterns,
            select_all=select_all,
            roles=roles,
            base_model=base_model,
            refresh_docs=refresh_docs,
            replace=replace,
            hf_logging=hf_logging,
            progress=progress,
            revision=commit,
        )

    # Spec 0007 hint for the Ctrl-C repeat; spec 0014 no-op and
    # metadata-only flags, so a pull that moved no bytes does not end
    # with the pull-success line (scripts and scrollback key on it).
    callbacks = PullCallbacks(compose_hint, emit_hint, rate_cap, ticker)
    try:
        info = repo_info
        if revision is not None:
            # Resolve once, before selection or transfer: the inventory,
            # every download, and every composed command use this commit.
            # Fetched here (one call, handed down) so the hints know it.
            info = fetch_repo_info(client, repo_id, revision)
            resolved_revision = info.commit
            if not plan:
                # The plan report carries its own copy of this line.
                typer.echo(revision_line(revision, info.commit))
        if not select_all and not patterns:
            if info is None:
                info = fetch_repo_info(client, repo_id, None)
            status = picker_status(path, repo_id, info)
            patterns = prompt_for_selection(info, repo_id, status)
        if plan:
            run_plan(
                path,
                repo_id,
                client,
                info,
                patterns=patterns,
                select_all=select_all,
                roles=roles,
                base_model=base_model,
                refresh_docs=refresh_docs,
                replace=replace,
                emit_hint=emit_hint,
                hf_logging=hf_logging,
                requested_revision=revision,
                progress=progress,
                max_rate=max_rate,
            )
            return

        # Spec 0026: the ticker lives inside the unwind, so leaving the
        # block on Ctrl-C / SIGTERM stops it before the handlers below
        # print the resume hint, which must stay the final line.
        # Spec 0025: SIGTERM / SIGHUP unwind like Ctrl-C while the pull
        # holds its claim, so a closed terminal releases the marker.
        with unwind_on_termination(), ticker or contextlib.nullcontext():
            model_dir = pull_model(
                path,
                repo_id,
                client,
                include=patterns,
                roles=roles,
                base_model=base_model,
                repo_info=info,
                refresh_docs=refresh_docs,
                replace=replace,
                select_all=select_all,
                # confirm_or_stop sanitizes hub-supplied prompt text and
                # converts unanswerable prompts to deterministic exits.
                confirm=lambda prompt: confirm_or_stop(prompt, yes),
                on_transfer_start=callbacks.on_transfer_start,
                # Spec 0029: a capped pull defers files over the plain-HTTP
                # limit, and warns here, before the preflight and any prompt.
                on_planned=callbacks.on_planned,
                defer_over_http_limit=rate_cap is not None,
                on_no_op=callbacks.mark_no_op,
                on_metadata_only=callbacks.mark_metadata_only,
                on_scope_recorded=callbacks.mark_scope_recorded,
                pin_archived_commit=revision is not None,
                progress=meter,
            )
    except PullDeclined as exc:
        # Spec 0021: the human answered the question — typed q, said no,
        # or pressed Ctrl-D at an interactive prompt. Nothing was
        # pulled, but nothing failed either, so this is a plain line on
        # stdout at exit 0, never the `error [domain]:` shape. Deliberately
        # NOT a PullError: exit_for_pull_error cannot reach it, so no
        # future fault domain can reclassify a decline as a failure.
        typer.echo(clean_text(str(exc), single_line=True))
        raise typer.Exit(code=0) from None
    except KeyboardInterrupt as exc:
        # Ctrl-C mid-transfer (spec 0007): repeat the hint as the final
        # line — directly above the next shell prompt — then exit
        # 128 + SIGINT. Never swallowed into a retry. SIGTERM / SIGHUP
        # arrive here as Terminated (spec 0025) and exit 128 + their
        # number; after SIGHUP the terminal may be gone, and a hint that
        # cannot be printed must not turn the exit into a traceback.
        signum = exc.signum if isinstance(exc, Terminated) else signal.SIGINT
        if callbacks.hint is not None:
            with contextlib.suppress(OSError):
                typer.echo(callbacks.hint)
        raise typer.Exit(code=128 + signum) from None
    except ArchiveError as exc:
        raise fail(str(exc)) from exc
    except UnmigratedArchiveError as exc:
        # pull refuses before calling here; discover reaches this gate
        # only after the picker, so it must map to the same exit 2.
        typer.echo(f"error [user input]: {clean_text(str(exc), single_line=True)}", err=True)
        raise typer.Exit(code=2) from exc
    except PullError as exc:
        exit_exc = exit_for_pull_error(exc)
        echo_recovery_hints(
            exc,
            repo_id,
            path,
            include=patterns,
            select_all=select_all,
            roles=roles,
            base_model=base_model,
            hf_logging=hf_logging,
            revision=resolved_revision,
            progress=progress,
            refresh_docs=refresh_docs,
            replace=replace,
            max_rate=max_rate,
        )
        raise exit_exc from exc
    echo_pull_outcome(
        repo_id,
        model_dir,
        no_op=callbacks.no_op,
        metadata_only=callbacks.metadata_only,
        scope_recorded=callbacks.scope_recorded,
        meter=meter,
        deferred=callbacks.deferred_count,
    )
    echo_deferred_follow_up(
        callbacks, rerun=lambda: compose_hint(RERUN_CAPPED_LEAD_IN), uncapped=compose_uncapped
    )
