"""Files a capped pull cannot fetch: the planning refusal and its commands (spec 0028).

A capped pull takes the client's plain HTTP path, which refuses a file
over ``MAX_HTTP_DOWNLOAD_SIZE`` (criterion 11). A file whose declared
size is over that limit refuses the capped pull at planning, before
anything is staged: stopping mid-transfer instead would lose the
staged files to the queued staging bug once the human ran the
recovery command. A file whose size the hub does not declare still
stops at transfer time, when the client refuses it. Both stops print
the same two commands: one uncapped pull per refused file, then the
capped resume as the final line. The size rule itself lives in
``hub.http_path``: only the hub package reads client constants.
"""

from collections.abc import Sequence
from pathlib import Path

import typer

from llm_preserver.cli.resume_hint import compose_uncapped_recovery
from llm_preserver.hub import PullHttpLimitError, RepoFile
from llm_preserver.hub.http_path import exceeds_http_limit, http_download_limit
from llm_preserver.pull_preflight import human_size
from llm_preserver.render import clean_text


def over_http_limit(planned: Sequence[RepoFile]) -> tuple[RepoFile, ...]:
    """The planned files whose declared size is over the plain-HTTP limit.

    Args:
        planned: The files the pull will download, in plan order. Only
            the to-download set is passed: an already-archived file is
            never fetched, so it cannot refuse a pull.

    Returns:
        The over-limit files in plan order; an undeclared size is never
        over (the transfer-time stop covers it).
    """
    return tuple(repo_file for repo_file in planned if exceeds_http_limit(repo_file.size))


def describe_over_limit(over: Sequence[RepoFile]) -> str:
    """Name each over-limit file with its size, and the limit it is over.

    Args:
        over: The files from :func:`over_http_limit`; not empty.

    Returns:
        One line, e.g. ``a.gguf (46.6 GiB, 50,000,000,001 bytes) is over
        the 50,000,000,000-byte limit of the plain HTTP path --max-rate
        needs``; several files are counted, then listed.
    """
    named = ", ".join(
        f"{clean_text(f.path, single_line=True)} ({human_size(f.size or 0)}, {f.size or 0:,} bytes)"
        for f in over
    )
    limit = f"the {http_download_limit():,}-byte limit of the plain HTTP path --max-rate needs"
    if len(over) == 1:
        return f"{named} is over {limit}"
    return f"{len(over)} files are over {limit}: {named}"


def refuse_over_http_limit(planned: Sequence[RepoFile]) -> None:
    """Refuse a capped pull whose to-download set holds an over-limit file.

    Passed to ``pull_model`` as its ``on_planned`` seam when a cap is
    set, so it runs after the advisories and before the disk preflight,
    the size confirmation, and any download.

    Args:
        planned: The files the pull will download, in plan order.

    Raises:
        PullHttpLimitError: At least one file's declared size is over
            the limit; it carries every such path so the CLI prints one
            uncapped recovery command per file (exit 2).
    """
    over = over_http_limit(planned)
    if not over:
        return
    commands = "the command below" if len(over) == 1 else "the commands below"
    raise PullHttpLimitError(
        f"{describe_over_limit(over)}, so this capped pull was refused before "
        f"downloading anything: pull without the cap with {commands}, then resume capped",
        paths=tuple(f.path for f in over),
    )


def echo_uncapped_recoveries(
    paths: Sequence[str],
    repo_id: str,
    archive_path: Path,
    *,
    revision: str | None,
    err: bool,
) -> None:
    """Print one uncapped recovery command per refused file.

    Args:
        paths: The refused files' hub paths, in plan order.
        repo_id: Exact hub repo id the pull targets.
        archive_path: Archive root as the CLI received it.
        revision: The resolved full commit the pull is pinned to, or None.
        err: Print to stderr (a stop) rather than stdout (a ``--plan``
            report).
    """
    for hub_path in paths:
        recovery = compose_uncapped_recovery(
            repo_id, archive_path, hub_path=hub_path, revision=revision
        )
        if recovery is not None:
            typer.echo(recovery, err=err)


def echo_http_limit_recovery(
    exc: PullHttpLimitError,
    repo_id: str,
    archive_path: Path,
    *,
    revision: str | None,
    resume_hint: str | None,
) -> None:
    """Print the uncapped recoveries, then the capped resume as the final line.

    Pasted in order, the commands finish the pull: each recovery fetches
    one refused file without the cap, and the resume fetches the rest
    capped, skipping those files because they are now archived.

    Args:
        exc: The planning refusal or the transfer-time stop, carrying
            the refused files' paths.
        repo_id: Exact hub repo id the pull targeted.
        archive_path: Archive root as the CLI received it.
        revision: The resolved full commit the pull was pinned to, or None.
        resume_hint: The capped resume line, or None when the repo id
            failed hint validation.
    """
    echo_uncapped_recoveries(exc.paths, repo_id, archive_path, revision=revision, err=True)
    if resume_hint is not None:
        typer.echo(resume_hint, err=True)
