"""Recovery commands printed under a planning stop on a changed file.

Spec 0020: a planning stop on a changed *documentation* file names
``--refresh-docs`` as the way out and fires before any transfer starts,
so the 0007 resume hint has not been composed yet and the human is told
a flag with nothing to append it to. ``compose_doc_refresh_hint``
composes the same command with that flag pinned on.

Spec 0027: the same stop on any other changed non-weight file names
``--replace``; ``compose_replace_hint`` appends the escaped hub path.

Spec 0028: a capped pull cannot fetch a file over the client's
plain-HTTP limit; ``compose_uncapped_recovery`` composes the command
that pulls just that file without the cap.

Spec 0029: a capped pull defers those files instead of refusing;
``compose_uncapped_rerun`` composes the same pull without the cap,
which fetches them once the capped pull has finished.
"""

import glob
from collections.abc import Sequence
from pathlib import Path

from llm_preserver.cli.resume_hint.command import _compose_pull_command
from llm_preserver.rate import ENV_NAME
from llm_preserver.render import clean_text

DOC_REFRESH_LEAD_IN = "to replace every changed documentation file and finish this pull"
REPLACE_LEAD_IN = "to replace this file, keep the archived copy, and finish this pull"
UNCAPPED_LEAD_IN = "to pull just this file without the cap"
_DEFERRED_TAIL = (
    f"pull the deferred files without the cap (env -u clears {ENV_NAME} for this one command)"
)
DEFERRED_LEAD_IN = f"after this pull has finished, {_DEFERRED_TAIL}"
PLAN_DEFERRED_LEAD_IN = f"after the capped pull above has finished, {_DEFERRED_TAIL}"
RERUN_CAPPED_LEAD_IN = "to re-run this pull capped"
RERUN_UNCAPPED_LEAD_IN = "to run this pull without the cap"


def compose_doc_refresh_hint(
    repo_id: str,
    archive_path: Path,
    *,
    include: Sequence[str] = (),
    select_all: bool = False,
    roles: Sequence[str] = (),
    base_model: str | None = None,
    replace: Sequence[str] = (),
    hf_logging: bool = False,
    progress: bool = False,
    revision: str | None = None,
    max_rate: str | None = None,
) -> str | None:
    """Compose the ``pull ... --refresh-docs`` command that clears a doc stop.

    Spec 0020. There is deliberately no ``refresh_docs`` parameter: this
    composer exists to pin the flag on, and a caller able to pass False
    could compose a command that does not resolve the stop it is printed
    under. The flag can never appear twice either — a doc stop implies
    ``--refresh-docs`` was absent, since the same ``is_doc_file``
    predicate that raises the stop is the one that would have suppressed
    it.

    Args:
        repo_id: Exact hub repo id the refused pull targeted.
        archive_path: Archive root as the CLI received it.
        include: fnmatch patterns the pull was shaped with.
        select_all: Whole-repo snapshot mode (--whole-repo).
        roles: Roles the refused pull would have assigned.
        base_model: Curator-asserted lineage to replay.
        replace: ``--replace`` patterns the run already had (spec 0027).
        hf_logging: Whether --hf-logging was in effect.
        progress: Whether --progress was in effect (spec 0026).
        revision: The resolved full commit to pin, or None (spec 0024).
        max_rate: The cap's canonical text, or None (spec 0028).

    Returns:
        The full recovery line, lead-in included — or None for a repo id
        that fails validation.
    """
    command = _compose_pull_command(
        repo_id,
        archive_path,
        include=include,
        select_all=select_all,
        roles=roles,
        base_model=base_model,
        refresh_docs=True,
        replace=replace,
        hf_logging=hf_logging,
        progress=progress,
        revision=revision,
        max_rate=max_rate,
    )
    if command is None:
        return None
    return f"{DOC_REFRESH_LEAD_IN}: {command}"


def compose_replace_hint(
    repo_id: str,
    archive_path: Path,
    *,
    hub_path: str,
    include: Sequence[str] = (),
    select_all: bool = False,
    roles: Sequence[str] = (),
    base_model: str | None = None,
    refresh_docs: bool = False,
    replace: Sequence[str] = (),
    hf_logging: bool = False,
    progress: bool = False,
    revision: str | None = None,
    max_rate: str | None = None,
) -> str | None:
    """Compose the ``pull ... --replace '<path>'`` command for a changed file.

    Spec 0027, the sibling of the doc hint. The conflicting hub path is
    ``glob.escape``d so it matches only itself (spec 0013's lesson: a
    filename carrying ``[`` or ``*`` would otherwise match nothing, or
    more than intended). A path that scrubbing would change prints no
    command at all, since the printed pattern would not be the one that
    matches.

    Args:
        repo_id: Exact hub repo id the refused pull targeted.
        archive_path: Archive root as the CLI received it.
        hub_path: The hub path of the changed file the stop named.
        include: fnmatch patterns the pull was shaped with.
        select_all: Whole-repo snapshot mode (--whole-repo).
        roles: Roles the refused pull would have assigned.
        base_model: Curator-asserted lineage to replay.
        refresh_docs: Whether --refresh-docs was in effect.
        replace: ``--replace`` patterns the run already had; the new one
            is appended after them.
        hf_logging: Whether --hf-logging was in effect.
        progress: Whether --progress was in effect (spec 0026).
        revision: The resolved full commit to pin, or None (spec 0024).
        max_rate: The cap's canonical text, or None (spec 0028).

    Returns:
        The full recovery line, lead-in included — or None.
    """
    pattern = glob.escape(hub_path)
    if clean_text(pattern, single_line=True) != pattern:
        return None
    command = _compose_pull_command(
        repo_id,
        archive_path,
        include=include,
        select_all=select_all,
        roles=roles,
        base_model=base_model,
        refresh_docs=refresh_docs,
        replace=[*replace, pattern],
        hf_logging=hf_logging,
        progress=progress,
        revision=revision,
        max_rate=max_rate,
    )
    if command is None:
        return None
    return f"{REPLACE_LEAD_IN}: {command}"


def compose_uncapped_recovery(
    repo_id: str,
    archive_path: Path,
    *,
    hub_path: str,
    revision: str | None = None,
) -> str | None:
    """Compose the command that pulls one over-limit file uncapped (spec 0028).

    The command is deliberately minimal: the repo, the archive, the one
    file as a ``glob.escape``d ``--include`` (spec 0013's rule, so the
    pattern matches only itself), and the pinned commit when the capped
    pull had one. Never ``--max-rate``, since the cap is the reason the
    file cannot be fetched, and none of the capped pull's other flags:
    the capped resume command printed beside it finishes the rest. A
    path that scrubbing would change prints no command at all.

    The command always starts with ``env -u LLM_PRESERVER_MAX_RATE``,
    whichever source set the cap. The variable may be exported in the
    shell the command is pasted into even when ``--max-rate`` set the
    cap (the flag wins over the variable), so without the prefix a
    flag cap over an exported variable prints an "uncapped" command
    that runs capped and stops again (criterion 11, second review
    round). ``env -u`` on an unset variable does nothing.

    Args:
        repo_id: Exact hub repo id the capped pull targets.
        archive_path: Archive root as the CLI received it.
        hub_path: The over-limit file's path in the hub repo.
        revision: The resolved full commit to pin, or None (spec 0024).

    Returns:
        The full recovery line, lead-in included — or None.
    """
    pattern = glob.escape(hub_path)
    if clean_text(pattern, single_line=True) != pattern:
        return None
    command = _compose_pull_command(repo_id, archive_path, include=[pattern], revision=revision)
    if command is None:
        return None
    return f"{UNCAPPED_LEAD_IN}: env -u {ENV_NAME} {command}"


def compose_uncapped_rerun(
    repo_id: str,
    archive_path: Path,
    *,
    include: Sequence[str] = (),
    select_all: bool = False,
    roles: Sequence[str] = (),
    base_model: str | None = None,
    refresh_docs: bool = False,
    replace: Sequence[str] = (),
    hf_logging: bool = False,
    progress: bool = False,
    revision: str | None = None,
    lead_in: str = DEFERRED_LEAD_IN,
) -> str | None:
    """Compose the capped pull's own command without the cap (spec 0029).

    The pull's shape, not a list of what is left: a remainder has a
    different shape, and shape decides the artifact, the doc layout,
    and what staging holds. Run after the capped pull, everything else
    is archived, so only the deferred files transfer; run early, its
    selection contains the capped one's, so staged bytes are reused,
    never cleared. Never ``--max-rate``; always the ``env -u`` prefix
    (see :func:`compose_uncapped_recovery`).

    Args:
        repo_id: Exact hub repo id the capped pull targets.
        archive_path: Archive root as the CLI received it.
        include: The capped pull's fnmatch patterns, as typed.
        select_all: Whole-repo snapshot mode (--whole-repo).
        roles: Roles the capped pull assigns.
        base_model: Curator-asserted lineage to replay.
        refresh_docs: Replay --refresh-docs.
        replace: --replace patterns to replay (spec 0027).
        hf_logging: Replay --hf-logging.
        progress: Replay --progress.
        revision: The resolved commit, only when the capped pull named
            ``--revision`` (spec 0024); a default-branch no-op writes no
            record, so a pinned command could hit the revision guard.
        lead_in: The words before the command.

    Returns:
        The full line, lead-in included, or None when the repo id or
        revision fails validation.
    """
    command = _compose_pull_command(
        repo_id,
        archive_path,
        include=include,
        select_all=select_all,
        roles=roles,
        base_model=base_model,
        refresh_docs=refresh_docs,
        replace=replace,
        hf_logging=hf_logging,
        progress=progress,
        revision=revision,
    )
    if command is None:
        return None
    return f"{lead_in}: env -u {ENV_NAME} {command}"
