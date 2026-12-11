"""The one way this tool runs git (spec 0031 criterion 9).

Every call is an argv list (never a shell string) with a timeout and an
environment built from scratch: no user or system config
(``GIT_CONFIG_GLOBAL=/dev/null``, ``GIT_CONFIG_NOSYSTEM=1``), no
terminal prompt, ``LC_ALL=C`` so error text parses the same everywhere,
``HOME`` set to a path that cannot exist (no ``~/.netrc`` or other
home-directory credential reaches git or curl), and only the proxy and
CA variables passed through. Nothing else from
the caller's environment reaches git: not ``GIT_DIR``, not
``GIT_CONFIG_PARAMETERS``, not ``GIT_ASKPASS``, not a token.

A bare repo's own ``config`` is an attack surface on a shared archive,
and isolating user and system config does not cover it. Command-line
``-c`` overrides beat it: credential helpers and ``core.askPass`` are
emptied, hooks point at ``/dev/null``, and only the policy's protocols
are allowed (``GIT_ALLOW_PROTOCOL``, which beats every ``protocol.*``
key a repo sets). The child runs from ``/`` so git never discovers the
caller's working-directory repo and its config.

git is looked up on ``PATH`` at call time (tests put a fake one there)
and handed to the child as an absolute path; the child gets no ``PATH``.
The version is checked once per binary. stderr is scrubbed of URL
userinfo before anything relays it.
"""

import logging
import os
import re
import shutil
import signal
import subprocess
from dataclasses import dataclass
from pathlib import Path

from llm_preserver.envelope import redact_userinfo
from llm_preserver.sources.errors import SourceEnvError
from llm_preserver.sources.urls import UrlPolicy

logger = logging.getLogger(__name__)

# Minimum git version, from git's release notes, retrieved 2026-12-10
# (https://github.com/git/git/tree/master/Documentation/RelNotes, read as
# raw .adoc files; GPL-2.0, consulted and paraphrased, not copied):
# - RelNotes/2.32.0.adoc: GIT_CONFIG_GLOBAL is introduced (the per-user
#   config override this runner sets). The newest feature confirmed, so
#   it sets the minimum.
# - RelNotes/2.29.0.adoc: fetch learns --no-write-fetch-head; the
#   "git maintenance" command is introduced.
# - RelNotes/2.24.0.adoc: the option parser learns --end-of-options.
# Not confirmed from a fetched source: the release that added fetch's
# --no-auto-maintenance (the option is in today's git-fetch(1); it runs
# "git maintenance", which arrived in 2.29, but neither the 2.29 nor the
# 2.30 notes name the option), GIT_ALLOW_PROTOCOL (the 2.6.1 notes
# describe restricting submodule protocols without naming the variable),
# ls-remote --refs, and config --blob / --name-only. All of these run on
# git 2.53, where the suite is tested; none is believed newer than 2.32.
MIN_GIT_VERSION = (2, 32)
"""The oldest git this tool runs (cited above: ``GIT_CONFIG_GLOBAL``, 2.32)."""

LOCAL_TIMEOUT = 120.0
"""Seconds for a git call that touches only the local repo."""

NETWORK_TIMEOUT = 24 * 3600.0
"""Hard cap in seconds for a fetch or ls-remote. A stall is caught much
sooner by :data:`STALL_OVERRIDES`; the cap only bounds a transfer that
keeps trickling, so a large repo on a slow link can still complete."""

# git-config(1), https://git-scm.com/docs/git-config, retrieved 2026-12-10
# (manual last updated in git 2.56.1; GPL-2.0, paraphrased): when an HTTP
# transfer stays below http.lowSpeedLimit bytes per second for longer
# than http.lowSpeedTime seconds, git aborts it. GIT_HTTP_LOW_SPEED_LIMIT
# and GIT_HTTP_LOW_SPEED_TIME would override them; neither passes
# through the scrubbed environment.
STALL_OVERRIDES = ("-c", "http.lowSpeedLimit=1000", "-c", "http.lowSpeedTime=300")
"""Abort a network call that stays below 1 KB/s for 5 minutes (criterion 9)."""

NO_HOME = os.devnull + "/llm-preserver-no-home"
"""The child's ``HOME``: under ``/dev/null``, a device, so it can never
exist (git and curl see ``ENOTDIR`` and read no home-directory file)."""

PASSTHROUGH_ENV = (
    "HTTPS_PROXY",
    "https_proxy",
    "NO_PROXY",
    "no_proxy",
    "SSL_CERT_FILE",
    "GIT_SSL_CAINFO",
)
"""The only caller variables a git child sees (spec 0031 criterion 9)."""

SAFETY_OVERRIDES = (
    "-c",
    "credential.helper=",
    "-c",
    "core.askPass=",
    "-c",
    "core.hooksPath=" + os.devnull,
)
"""Command-line config that beats a hostile repo-local ``config``."""

_VERSION_RE = re.compile(r"git version (\d+)\.(\d+)")
_checked_versions: dict[tuple[str, int], tuple[int, int]] = {}


@dataclass(frozen=True)
class GitResult:
    """A finished git call.

    Attributes:
        returncode: git's exit status.
        stdout: Standard output, decoded as UTF-8 (invalid bytes replaced).
        stderr: Standard error, scrubbed of URL userinfo.
    """

    returncode: int
    stdout: str
    stderr: str


def git_environment(policy: UrlPolicy | None = None) -> dict[str, str]:
    """The child environment: built from scratch, plus the passthrough list.

    ``GIT_ALLOW_PROTOCOL`` names the policy's transports. Unlike the
    ``-c protocol.*`` overrides, it beats every ``protocol.*`` key, so a
    repo-local ``protocol.ext.allow=always`` cannot enable ``ext::``.

    git(1), https://git-scm.com/docs/git, retrieved 2026-12-10 (manual
    last updated in git 2.56.0; GPL-2.0, paraphrased, not copied):
    ``GIT_ALLOW_PROTOCOL``, a colon-separated list, makes git act as if
    ``protocol.allow`` were ``never`` with each listed protocol's
    ``protocol.<name>.allow`` set to ``always``, overriding config.
    ``GIT_CONFIG_GLOBAL`` replaces the per-user config files, and
    ``/dev/null`` skips that level. ``GIT_CONFIG_NOSYSTEM`` true skips
    the system-wide config. ``GIT_TERMINAL_PROMPT`` false stops git from
    prompting on the terminal (for HTTP credentials, for one).
    """
    active = policy if policy is not None else UrlPolicy()
    env = {
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_ALLOW_PROTOCOL": ":".join(active.allowed_protocols()),
        "LC_ALL": "C",
        "HOME": NO_HOME,
    }
    for name in PASSTHROUGH_ENV:
        value = os.environ.get(name)
        if value is not None:
            env[name] = value
    return env


def run_git(
    args: list[str],
    *,
    timeout: float,
    policy: UrlPolicy | None = None,
) -> GitResult:
    """Run ``git <args>`` safely and return what it did.

    Args:
        args: Arguments after ``git``; absolute paths for any repo
            (``--git-dir``), since the child runs from ``/``.
        timeout: Seconds before git (and its children) are killed.
        policy: Which protocols git may use; HTTPS-only when None.

    Returns:
        The exit status and output. A non-zero status is returned, not
        raised: the caller decides what a failure means.

    Raises:
        SourceEnvError: git is missing or older than
            :data:`MIN_GIT_VERSION`, or the call timed out (exit 3).
    """
    git = _resolve_git()
    active = policy if policy is not None else UrlPolicy()
    argv = [git, *SAFETY_OVERRIDES, *active.protocol_overrides(), *args]
    logger.debug("running git %s", redact_userinfo(" ".join(args)))
    return _run(argv, timeout, git_environment(active))


def run_network_git(args: list[str], *, policy: UrlPolicy | None = None) -> GitResult:
    """:func:`run_git` for a call that talks to a remote (fetch, ls-remote).

    Adds :data:`STALL_OVERRIDES` and the :data:`NETWORK_TIMEOUT` cap.

    Raises:
        SourceEnvError: As :func:`run_git`.
    """
    return run_git([*STALL_OVERRIDES, *args], timeout=NETWORK_TIMEOUT, policy=policy)


def _resolve_git() -> str:
    """The absolute path of a new-enough git on the caller's ``PATH``."""
    found = shutil.which("git", path=os.environ.get("PATH", os.defpath))
    if found is None:
        raise SourceEnvError(
            "git is not installed (no 'git' on PATH); install git "
            f"{'.'.join(map(str, MIN_GIT_VERSION))} or newer"
        )
    git = str(Path(found).resolve())
    try:
        stamp = Path(git).stat().st_mtime_ns
    except OSError as exc:
        raise SourceEnvError(f"cannot run git at {git}: {exc.strerror}") from exc
    version = _checked_versions.get((git, stamp))
    if version is None:
        version = _probe_version(git)
        _checked_versions[(git, stamp)] = version
    if version < MIN_GIT_VERSION:
        need = ".".join(map(str, MIN_GIT_VERSION))
        raise SourceEnvError(
            f"git at {git} is version {version[0]}.{version[1]}; this tool needs git "
            f"{need} or newer — upgrade git"
        )
    return git


def _probe_version(git: str) -> tuple[int, int]:
    result = _run([git, "version"], LOCAL_TIMEOUT, git_environment())
    match = _VERSION_RE.search(result.stdout)
    if result.returncode != 0 or match is None:
        raise SourceEnvError(f"cannot tell which git {git} is: 'git version' did not answer")
    return int(match[1]), int(match[2])


def _run(argv: list[str], timeout: float, env: dict[str, str]) -> GitResult:
    """Run ``argv`` in its own process group; kill the whole group on timeout.

    git fetch spawns helpers (``git-remote-https``) that hold the output
    pipes; killing only git would leave the read waiting on them.
    """
    try:
        process = subprocess.Popen(  # noqa: S603 - argv list, absolute git, scrubbed env
            argv,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=env,
            cwd=os.sep,
            start_new_session=True,
        )
    except OSError as exc:
        raise SourceEnvError(f"cannot run git at {argv[0]}: {exc.strerror}") from exc
    try:
        out, err = process.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        _kill_group(process)
        raise SourceEnvError(
            f"git timed out after {timeout:g} seconds and was stopped; check the network and re-run"
        ) from None
    except BaseException:
        # Ctrl-C reaches only the foreground group; git runs in its own.
        _kill_group(process)
        raise
    return GitResult(
        returncode=process.returncode,
        stdout=out.decode("utf-8", errors="replace"),
        stderr=redact_userinfo(err.decode("utf-8", errors="replace")),
    )


def _kill_group(process: "subprocess.Popen[bytes]") -> None:
    killpg = getattr(os, "killpg", None)
    try:
        if killpg is not None:
            killpg(process.pid, signal.SIGKILL)
        else:  # pragma: no cover - POSIX always has killpg
            process.kill()
    except OSError:
        pass  # already gone
    process.communicate()
