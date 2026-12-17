"""Recovery lines printed beside a pull's fault-domain error.

Split out of ``flow`` (spec 0026 pass 1) so the pull flow stays under
the file-size cap as it grows: these are the lines that turn a stop into
a next step, and each is chosen by the exception's *type*, never by its
message text.
"""

from collections.abc import Sequence
from pathlib import Path

import typer

from llm_preserver.cli.pull_exec.http_limit import echo_http_limit_recovery
from llm_preserver.cli.resume_hint import (
    RERUN_UNCAPPED_LEAD_IN,
    compose_doc_refresh_hint,
    compose_replace_hint,
    compose_resume_hint,
    compose_uncapped_rerun,
)
from llm_preserver.hub import (
    PullDocRefreshError,
    PullError,
    PullHttpLimitError,
    PullInvalidIdError,
    PullReplaceableError,
)
from llm_preserver.ollama_name_hint import ollama_shape_hint


def echo_recovery_hints(
    exc: PullError,
    repo_id: str,
    path: Path,
    *,
    include: list[str],
    select_all: bool,
    roles: tuple[str, ...],
    base_model: str | None,
    hf_logging: bool,
    revision: str | None,
    progress: bool = False,
    refresh_docs: bool = False,
    replace: Sequence[str] = (),
    max_rate: str | None = None,
) -> None:
    """Print the recovery command a pull error has one for, on stderr.

    Args:
        exc: The pull error about to be mapped to its exit.
        repo_id: The repo the pull targeted.
        path: The archive root.
        include: The patterns this run used (possibly picked
            interactively, which is why the command must be composed).
        select_all: Whether the run was ``--whole-repo``.
        roles: Roles the run was assigning.
        base_model: The run's ``--base-model`` assertion.
        hf_logging: Whether ``--hf-logging`` was in effect.
        revision: The commit a ``--revision`` resolved to, or None.
        progress: Whether ``--progress`` was in effect (spec 0026).
        refresh_docs: Whether ``--refresh-docs`` was in effect.
        replace: The ``--replace`` patterns in effect (spec 0027); every
            composed command replays them.
        max_rate: The cap's canonical text, or None (spec 0028); the
            capped resume printed under a plain-HTTP limit stop keeps it.
    """
    if isinstance(exc, PullDocRefreshError):
        # Spec 0020: this stop fires inside prepare_pull — before the
        # on_transfer_start seam that composes the 0007 hint — so the
        # human is told to re-run with a flag and has no command to
        # append it to. Compose it here, from the shape this run already
        # holds.
        recovery = compose_doc_refresh_hint(
            repo_id,
            path,
            include=include,
            select_all=select_all,
            roles=roles,
            base_model=base_model,
            replace=replace,
            hf_logging=hf_logging,
            progress=progress,
            revision=revision,
            max_rate=max_rate,
        )
        if recovery is not None:
            typer.echo(recovery, err=True)
    if isinstance(exc, PullReplaceableError):
        # Spec 0027: the same planning stop for any other changed file
        # that is not a weight. The carrier names the hub path, because
        # only planning knows which file conflicted.
        replacement = compose_replace_hint(
            repo_id,
            path,
            hub_path=exc.hub_path,
            include=include,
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
        if replacement is not None:
            typer.echo(replacement, err=True)
    if isinstance(exc, PullHttpLimitError) and exc.rerun_uncapped:
        # Spec 0029 criterion 9: deferral would have left only docs. The
        # same pull without the cap finishes it in one run, in the same
        # artifact and doc layout; nothing follows it.
        rerun = compose_uncapped_rerun(
            repo_id,
            path,
            include=include,
            select_all=select_all,
            roles=roles,
            base_model=base_model,
            refresh_docs=refresh_docs,
            replace=replace,
            hf_logging=hf_logging,
            progress=progress,
            revision=revision,
            lead_in=RERUN_UNCAPPED_LEAD_IN,
        )
        if rerun is not None:
            typer.echo(rerun, err=True)
    elif isinstance(exc, PullHttpLimitError):
        # Spec 0028: a capped pull met a file over the plain-HTTP limit,
        # here only at transfer (an undeclared size). Not a dead end: one
        # uncapped command per file, then the capped resume for the rest
        # as the final line. Composed here, from the shape this run holds.
        resume_hint = compose_resume_hint(
            repo_id,
            path,
            include=include,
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
        echo_http_limit_recovery(exc, repo_id, path, revision=revision, resume_hint=resume_hint)
    if isinstance(exc, PullInvalidIdError):
        # Spec 0013: an Ollama-shaped id gets the deterministic recovery
        # command appended to the 0011 error. Detection lives in the
        # error path only; the id is never rewritten and the exit code is
        # unchanged.
        shape_hint = ollama_shape_hint(repo_id)
        if shape_hint is not None:
            typer.echo(shape_hint, err=True)
