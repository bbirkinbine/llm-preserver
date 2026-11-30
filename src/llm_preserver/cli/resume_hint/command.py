"""The one quoting path every composed ``pull`` command goes through.

``_compose_pull_command`` owns the repo-id and revision validation and
the scrub-then-quote — load-bearing security behavior (spec 0007's
review round), and not something to reimplement per caller. Every
composer in this package (``resume`` and ``recovery``) wraps it and adds
only its own lead-in.
"""

import shlex
from collections.abc import Sequence
from pathlib import Path

from llm_preserver.hub_discovery import looks_like_repo_id
from llm_preserver.render import clean_text
from llm_preserver.revision import is_full_sha


def _compose_pull_command(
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
) -> str | None:
    """Compose the direct ``pull`` command replaying a pull's shape.

    The archive path prints resolved to absolute: the pasted command
    must work from any working directory and in a shell without
    ``$LLM_PRESERVER_ARCHIVE`` set. Every part is control-character
    scrubbed *then* shell-quoted, so the printed line is byte-faithful
    to what will parse and a pattern like ``*Q4_K_M*`` cannot glob on
    paste. ``--yes`` never rides — the re-run asks its own size
    confirmation, which usefully shows how much is left to download.

    Args:
        repo_id: Exact hub repo id the pull targets. Hub-supplied via
            discover, so it is validated here: a value not shaped like
            a repo id (e.g. leading ``-``) must never become a future
            argv token, where shell quoting cannot protect it.
        archive_path: Archive root as the CLI received it.
        include: fnmatch patterns; each rides as a repeated --include.
        select_all: Whole-repo snapshot mode (--whole-repo).
        roles: Roles assigned at pull time.
        base_model: Curator-asserted lineage, replayed like a role.
        refresh_docs: Whether --refresh-docs rides along.
        replace: ``--replace`` patterns (spec 0027), each a repeated
            flag, duplicates dropped. A resumed run that lost them would
            stop again on the file it was told to replace.
        hf_logging: Whether --hf-logging rides along.
        progress: Whether --progress rides along (spec 0026).
        revision: The *resolved* full commit to pin as ``--revision``
            (spec 0024), or None when the pull named no revision. Never
            a branch or tag: a moving pointer would let a resumed pull
            switch trees, so anything not 40-hex composes nothing.
        max_rate: The cap's canonical text (spec 0028), or None when the
            pull ran uncapped. Rides as ``--max-rate <text>`` even when
            the cap came from ``LLM_PRESERVER_MAX_RATE``, so the pasted
            command is capped in any shell.

    Returns:
        The command line alone, no lead-in — or None for a repo id or
        revision that fails validation (no command beats a
        booby-trapped one).
    """
    if not looks_like_repo_id(repo_id) or "/" not in repo_id:
        return None
    if revision is not None and not is_full_sha(revision):
        return None
    parts = ["llm-preserver", "pull", repo_id, str(archive_path.resolve())]
    if revision is not None:
        parts.extend(["--revision", revision])
    if select_all:
        parts.append("--whole-repo")
    for pattern in include:
        parts.extend(["--include", pattern])
    for role in roles:
        parts.extend(["--role", role])
    if base_model is not None:
        # Curator judgment, exactly like --role: a resumed pull that
        # dropped it would silently lose the lineage assertion.
        parts.extend(["--base-model", base_model])
    if refresh_docs:
        parts.append("--refresh-docs")
    for pattern in dict.fromkeys(replace):
        parts.extend(["--replace", pattern])
    if hf_logging:
        parts.append("--hf-logging")
    if progress:
        parts.append("--progress")
    if max_rate is not None:
        parts.extend(["--max-rate", max_rate])
    return " ".join(shlex.quote(clean_text(part, single_line=True)) for part in parts)
