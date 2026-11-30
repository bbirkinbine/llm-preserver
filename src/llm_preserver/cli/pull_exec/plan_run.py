"""The ``pull --plan`` branch of the shared pull flow (spec 0005).

Extracted from ``flow.py`` (spec 0024) so the plan branch and the
pull branch each stay readable. The plan prepares through the same
code path a real pull executes, reports, and exits: confirmations are
recorded as would-ask lines, never asked.
"""

from collections.abc import Sequence
from pathlib import Path

import typer

from llm_preserver.cli.pull_exec.http_limit import (
    describe_over_limit,
    echo_uncapped_recoveries,
    over_http_limit,
)
from llm_preserver.cli.resume_hint import compose_resume_hint
from llm_preserver.hub import HubClientProtocol, RepoInfo
from llm_preserver.pull_inputs import validated_base_model, validated_roles
from llm_preserver.pull_preflight import require_disk_budget
from llm_preserver.pull_prepare import prepare_pull
from llm_preserver.pull_report import render_plan
from llm_preserver.render import clean_text


def run_plan(
    path: Path,
    repo_id: str,
    client: HubClientProtocol,
    info: RepoInfo | None,
    *,
    patterns: list[str],
    select_all: bool,
    roles: tuple[str, ...],
    base_model: str | None,
    refresh_docs: bool,
    emit_hint: bool,
    hf_logging: bool,
    requested_revision: str | None = None,
    progress: bool = False,
    replace: Sequence[str] = (),
    max_rate: str | None = None,
) -> None:
    """Prepare, report, and preflight a dry-run pull; write nothing.

    Args:
        path: An initialized archive root.
        repo_id: Exact hub repo id to plan.
        client: The hub seam.
        info: Pre-fetched metadata, or None to fetch in ``prepare_pull``.
        patterns: The selection patterns (typed or chosen interactively).
        select_all: Whole-tree snapshot mode.
        roles: Roles a real pull would assign (validated here).
        base_model: Curator-asserted lineage (validated here).
        refresh_docs: Plan replacements for changed doc files.
        replace: ``--replace`` patterns (spec 0027).
        emit_hint: Whether to print the follow-up pull command.
        hf_logging: Whether the follow-up command replays --hf-logging.
        requested_revision: The ``--revision`` value as typed, or None;
            when set, the report names it beside the resolved commit and
            the follow-up command pins that commit (spec 0024).
        progress: Whether the follow-up command replays --progress
            (spec 0026); a dry run itself prints no progress lines.
        max_rate: The cap's canonical text, or None when uncapped,
            replayed by the follow-up command (spec 0028); a dry run
            itself logs no cap line. A capped plan reports each file the
            real pull would refuse as over the plain-HTTP limit, with its
            uncapped recovery and the capped resume (criterion 11).

    Raises:
        PullError: Planning faults, mapped by the caller.
        PullPreflightError: Via ``require_disk_budget`` when the plan
            does not fit — after the report prints (exit 3).
    """
    # Roles validate here too: plan exit 0 must mean the real command
    # would proceed, and a bad --role would exit 2.
    validated_roles(roles)
    validated_base_model(base_model)
    would_ask: list[str] = []

    def record_prompt(prompt: str) -> bool:
        would_ask.append(clean_text(prompt, single_line=True))
        return True

    prep = prepare_pull(
        path,
        repo_id,
        client,
        include=patterns,
        repo_info=info,
        refresh_docs=refresh_docs,
        replace=replace,
        select_all=select_all,
        confirm=record_prompt,
        pin_archived_commit=requested_revision is not None,
    )
    for line in render_plan(prep, would_ask, requested_revision=requested_revision):
        if line.startswith("warning:"):
            # Likely human error —
            # highlight it; click strips color off-terminal.
            typer.secho(line, fg=typer.colors.YELLOW, bold=True)
        else:
            typer.echo(line)
    revision = None if requested_revision is None else prep.info.commit
    # Only the to-download set: an archived file cannot refuse the pull.
    over = () if max_rate is None else over_http_limit([p.repo_file for p in prep.plan.to_download])
    if over:
        typer.secho(
            f"warning: {describe_over_limit(over)}, so the capped pull would be refused "
            "before downloading anything: pull without the cap first, then resume capped",
            fg=typer.colors.YELLOW,
            bold=True,
        )
        echo_uncapped_recoveries(
            [f.path for f in over], repo_id, path, revision=revision, err=False
        )
    if emit_hint or over:
        # No --model: plan mode recorded the confirmations instead of
        # asking; the destination is the typed repo and the hint must
        # not bake one in (0006 adjudication). No --plan: the follow-up
        # wanted is the real pull. An over-limit report owes it even to
        # a typed shape: it is the second of the two commands to paste.
        plan_hint = compose_resume_hint(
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
            revision=revision,
            max_rate=max_rate,
        )
        if plan_hint is not None:
            typer.echo(plan_hint)
    # After the report, so an over-budget plan still prints before
    # refusing (exit 3, scripts gate on it).
    require_disk_budget(path, prep.needed_bytes, prep.disk_free)
