"""The resume hint: the command that continues an interrupted pull.

Spec 0007: when a pull's shape was assembled interactively — the
discover handoff or pull's interactive file listing — the exact direct
``pull`` command exists nowhere the user can retrieve it (shell history
holds only the ``discover`` invocation). ``compose_resume_hint``
composes that command as one shell-safe line for ``run_pull`` to print
before the first byte transfers and again when Ctrl-C interrupts the
transfer. Pull is idempotent over already-archived files (the skip
matrix in ``pull_plan``), so the printed command is a true continue, not
a re-download.
"""

from collections.abc import Sequence
from pathlib import Path

from llm_preserver.cli.resume_hint.command import _compose_pull_command

RESUME_HINT_LEAD_IN = "to continue this pull later"


def compose_resume_hint(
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
    max_rate: str | None = None,
    lead_in: str = RESUME_HINT_LEAD_IN,
) -> str | None:
    """Compose the one-line direct ``pull`` command that resumes this pull.

    Args:
        repo_id: Exact hub repo id the pull targets.
        archive_path: Archive root as the CLI received it.
        include: fnmatch patterns; each rides as a repeated --include.
        select_all: Whole-repo snapshot mode (--whole-repo).
        roles: Roles assigned at pull time.
        base_model: Curator-asserted lineage, replayed like a role.
        refresh_docs: Whether --refresh-docs was in effect.
        replace: The ``--replace`` patterns in effect (spec 0027).
        hf_logging: Whether --hf-logging was in effect; it rides along
            because the stalled-transfer scenario the hint serves is
            the one the flag exists for (spec 0008). ``--verbose``
            deliberately does not — the hint replays the pull's shape
            and this one diagnostic flag, nothing else.
        progress: Whether --progress was in effect; it rides along for
            the same reason (spec 0026): a resumed agent-driven pull
            needs the same legible output as the one interrupted.
        revision: The resolved full commit to pin, or None (spec 0024).
        max_rate: The cap's canonical text, or None (spec 0028).
        lead_in: The words before the command; spec 0029's re-run line
            passes its own.

    Returns:
        The full hint line, lead-in included — or None for a repo id
        that fails validation.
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
        max_rate=max_rate,
    )
    if command is None:
        return None
    return f"{lead_in}: {command}"
