"""Files a capped pull cannot fetch: deferral, refusal, and their commands.

A capped pull takes the client's plain HTTP path, which refuses a file
over ``MAX_HTTP_DOWNLOAD_SIZE``. Spec 0029: a file whose declared size
is over that limit is **deferred**. Planning leaves it out of the run,
the pull warns which files it left and why, archives the rest at the
cap, and ends with the same pull without the cap, which fetches the
deferred files once this pull has finished. Its selection contains the
capped one's, so staged capped bytes are reused, never cleared, and a
capped pull that deferred files keeps its staging leaf (the queued
staging bug made spec 0028 refuse instead).

Two stops remain. When deferral would leave no weight to fetch, the
capped pull refuses before any transfer: a docs-only "success" is noise
(criterion 9), and its recovery is the same pull without the cap. A
file whose size the hub does not declare still stops at transfer time,
when the client refuses it, with spec 0028's per-file uncapped command
and the capped resume as the final line. The size rule itself lives in
``hub.http_path``: only the hub package reads client constants.
"""

import logging
from collections.abc import Sequence
from pathlib import Path

import typer

from llm_preserver.cli.resume_hint import compose_uncapped_recovery
from llm_preserver.hub import PullHttpLimitError, RepoFile
from llm_preserver.hub.http_path import http_download_limit
from llm_preserver.pull_plan import PlannedDownload
from llm_preserver.pull_preflight import human_size
from llm_preserver.pull_prepare import PullPreparation
from llm_preserver.render import clean_text
from llm_preserver.selection import is_weight_file

logger = logging.getLogger(__name__)


def _files(count: int) -> str:
    return "1 file" if count == 1 else f"{count} files"


def _deferred_bytes(deferred: Sequence[PlannedDownload]) -> int:
    return sum(planned.repo_file.size or 0 for planned in deferred)


def describe_over_limit(over: Sequence[RepoFile]) -> str:
    """Name each over-limit file with its size, and the limit it is over.

    Args:
        over: The over-limit files; not empty.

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


def deferral_warning_lines(deferred: Sequence[PlannedDownload]) -> list[str]:
    """The planning WARNING block: a header, then one line per deferred file.

    Args:
        deferred: ``prep.deferred``; not empty.

    Returns:
        The header line, then ``  <path> (<size>, <bytes> bytes)`` per
        file in plan order. One line each, so a file never hides in the
        middle of a wrapped sentence.
    """
    count = len(deferred)
    verb = "is" if count == 1 else "are"
    them = "it" if count == 1 else "them"
    header = (
        f"{_files(count)} {verb} over the {http_download_limit():,}-byte limit of the plain "
        f"HTTP path --max-rate needs, so this pull will not download {them} "
        f"({human_size(_deferred_bytes(deferred))} deferred):"
    )
    rows = [
        f"  {clean_text(p.repo_file.path, single_line=True)} "
        f"({human_size(p.repo_file.size or 0)}, {p.repo_file.size or 0:,} bytes)"
        for p in deferred
    ]
    return [header, *rows]


def leaves_no_weight(prep: PullPreparation) -> bool:
    """Whether deferral left this run fetching only non-weight files (criterion 9).

    A weight this run adopts or recovers counts as a weight left. An
    empty set left to fetch is the no-op (criterion 7), not this stop.

    Args:
        prep: The pull's preparation.

    Returns:
        True when files were deferred, something is left to download,
        and nothing left to download, adopt or recover is a weight.
    """
    if not prep.deferred or not prep.plan.to_download:
        return False
    left = [p.repo_file.path for p in prep.plan.to_download]
    left.extend(entry.path for entry in [*prep.plan.adopted, *prep.plan.recovered])
    return not any(is_weight_file(path) for path in left)


def defer_or_refuse(prep: PullPreparation) -> None:
    """Warn about deferred files, or refuse a docs-only capped pull.

    Passed to ``pull_model`` as its ``on_planned`` seam, so it runs
    after the advisories and before the disk preflight, the size
    confirmation, and any download. A no-op on an uncapped pull, which
    never defers.

    Args:
        prep: The pull's preparation.

    Raises:
        PullHttpLimitError: Deferral left no weight to fetch; flagged
            ``rerun_uncapped`` so the CLI prints the same pull without
            the cap (exit 2).
    """
    if not prep.deferred:
        return
    if leaves_no_weight(prep):
        over = [planned.repo_file for planned in prep.deferred]
        raise PullHttpLimitError(
            f"{describe_over_limit(over)}, so this capped pull was refused before downloading "
            "anything: run it without the cap with the command below",
            paths=tuple(f.path for f in over),
            rerun_uncapped=True,
        )
    for line in deferral_warning_lines(prep.deferred):
        logger.warning("%s", line)


def follow_up_commit(prep: PullPreparation, *, moved: bool) -> str | None:
    """The commit the uncapped follow-up pins to: where the archived files sit.

    The follow-up re-plans the capped pull's whole selection, so without
    a pin an upstream re-upload of any weight the capped run archived
    stops it at the immutability check, and nothing printed could fetch
    the deferred files (review round 2). Pinned, the deferred files come
    from the same tree as their siblings, and the ``--revision`` guard
    passes by construction.

    Args:
        prep: The pull's preparation.
        moved: This run writes the record (bytes moved or adopted), which
            records the artifact at the hub commit it planned against.

    Returns:
        ``prep.info.commit`` when this run records; otherwise the
        artifact's recorded commit, or None when nothing is recorded.
    """
    if moved:
        return prep.info.commit
    artifacts = prep.record.artifacts if prep.record is not None else []
    for artifact in artifacts:
        if artifact.format == prep.subdir and artifact.revision is not None:
            return artifact.revision
    return None


def echo_deferred_end_lines(
    prep: PullPreparation,
    *,
    rerun_hint: str | None,
    uncapped_hint: str | None,
) -> None:
    """Print the short WARNING, the capped re-run, and the uncapped command last.

    Only a capped pull that finished reaches this: an interrupted or
    failed one prints its capped resume alone, as any pull does.

    Args:
        prep: The pull's preparation; ``prep.deferred`` not empty.
        rerun_hint: The capped re-run line, or None for a no-op, where a
            capped re-run would be another no-op.
        uncapped_hint: The same pull without the cap
            (``compose_uncapped_rerun``), or None when it could not be
            composed.
    """
    count = len(prep.deferred)
    still = "it is" if count == 1 else "they are"
    typer.secho(
        f"WARNING: deferred {_files(count)} ({human_size(_deferred_bytes(prep.deferred))}) "
        f"over the plain-HTTP limit; {still} not archived yet",
        fg=typer.colors.YELLOW,
        bold=True,
    )
    if rerun_hint is not None:
        typer.echo(rerun_hint)
    if uncapped_hint is not None:
        typer.echo(uncapped_hint)


def echo_http_limit_recovery(
    exc: PullHttpLimitError,
    repo_id: str,
    archive_path: Path,
    *,
    revision: str | None,
    resume_hint: str | None,
) -> None:
    """Print one uncapped command per file, then the capped resume last.

    The undeclared-size transfer-time stop (spec 0028, unchanged by
    0029). Pasted in order, the commands finish the pull: the first
    fetches the refused file without the cap, and the resume fetches the
    rest capped, skipping it because it is now archived.

    Args:
        exc: The transfer-time stop, carrying the refused file's path.
        repo_id: Exact hub repo id the pull targeted.
        archive_path: Archive root as the CLI received it.
        revision: The resolved full commit the pull was pinned to, or None.
        resume_hint: The capped resume line, or None when the repo id
            failed hint validation.
    """
    for hub_path in exc.paths:
        recovery = compose_uncapped_recovery(
            repo_id, archive_path, hub_path=hub_path, revision=revision
        )
        if recovery is not None:
            typer.echo(recovery, err=True)
    if resume_hint is not None:
        typer.echo(resume_hint, err=True)
