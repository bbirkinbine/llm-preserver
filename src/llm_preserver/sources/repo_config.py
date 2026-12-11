"""The repo-config allowlist (spec 0031 criterion 9, Checkpoint 1).

A bare repo's own ``config`` and ``objects/info/alternates`` are read by
every git call on it, and ``-c`` overrides cannot neutralize every key
(``core.alternateRefsCommand`` runs a command during a fetch;
``url.*.insteadOf`` reroutes one). So before any git call on an
existing bare repo, its config may hold only the keys this tool's own
setup writes, and no alternates file may exist. Anything else means the
repo was altered outside the tool, and the command refuses at exit 5
naming the key, never its value.

The keys come from ``git init --quiet --bare --template=`` (as
:func:`llm_preserver.sources.add.init_bare_repo` runs it) plus the
tool's two ``git config`` writes. Inspected on git 2.53 (macOS, APFS):
``core.repositoryformatversion``, ``core.filemode``, ``core.bare``,
``core.ignorecase``, ``core.precomposeunicode``, ``gc.auto``,
``fetch.prune``. ``git init`` also writes, depending on platform and
filesystem: ``core.symlinks`` (a filesystem without symlinks),
``core.logallrefupdates`` (older gits), and ``extensions.objectformat``
/ ``extensions.refstorage`` (a SHA-256 or reftable default, git 3.0).
None of them runs a command or redirects a fetch.
"""

import os
from pathlib import Path

from llm_preserver.envelope import redact_userinfo
from llm_preserver.render import clean_text
from llm_preserver.sources.errors import SourceIntegrityError
from llm_preserver.sources.git import LOCAL_TIMEOUT, run_git
from llm_preserver.sources.urls import UrlPolicy

TOOL_CONFIG_KEYS = frozenset(
    {
        "core.repositoryformatversion",
        "core.filemode",
        "core.bare",
        "core.ignorecase",
        "core.precomposeunicode",
        "core.symlinks",
        "core.logallrefupdates",
        "extensions.objectformat",
        "extensions.refstorage",
        "gc.auto",
        "fetch.prune",
    }
)
"""Every config key a repo this tool created may hold (lowercase, as
``git config --list`` names them)."""

ALTERNATES = Path("objects") / "info" / "alternates"


def require_tool_config(repo: Path, policy: UrlPolicy | None = None) -> None:
    """Refuse a bare repo altered outside this tool, before git touches it.

    A ``repo`` that does not exist, or that holds neither a config nor
    ``HEAD`` (an ``add`` stopped before ``git init``), passes: git has
    nothing of it to read.

    Args:
        repo: The bare repo's absolute path.
        policy: Passed through to the runner.

    Raises:
        SourceIntegrityError: ``objects/info/alternates`` exists, the
            config is missing (beside a ``HEAD``), a symlink,
            unparseable, or holds a key outside
            :data:`TOOL_CONFIG_KEYS` (exit 5).
        SourceEnvError: git is missing or too old (exit 3).
    """
    if not repo.is_dir():
        return
    if os.path.lexists(repo / ALTERNATES):
        raise _altered(repo, f"has {ALTERNATES.as_posix()}, which this tool never writes")
    config = repo / "config"
    if config.is_symlink():
        raise _altered(repo, "has a symlinked config")
    if not config.is_file():
        if os.path.lexists(repo / "HEAD"):
            raise _altered(repo, "has no config file")
        return
    result = run_git(
        ["config", "--file", str(config), "--no-includes", "-z", "--name-only", "--list"],
        timeout=LOCAL_TIMEOUT,
        policy=policy,
    )
    if result.returncode != 0:
        raise _altered(repo, "has a config file git cannot parse")
    for name in result.stdout.split("\0"):
        if name and name.lower() not in TOOL_CONFIG_KEYS:
            shown = clean_text(redact_userinfo(key_shape(name)), single_line=True)
            raise _altered(repo, f"has the config key '{shown}', which this tool never writes")


def key_shape(name: str) -> str:
    """``name`` with any subsection shown as ``*`` (``url.*.insteadof``).

    A subsection (``url.<base>.insteadOf``) is free text whoever edited
    the file chose, possibly a host or a token; the section and key
    name the problem without echoing it.
    """
    section, _, rest = name.partition(".")
    if "." not in rest:
        return name
    return f"{section}.*.{rest.rpartition('.')[2]}"


def _altered(repo: Path, what: str) -> SourceIntegrityError:
    return SourceIntegrityError(
        f"the bare repo at {repo} {what}: it was altered outside llm-preserver, so no "
        "git command will run on it; inspect it by hand, or move it aside and re-run "
        "'sources add'"
    )
