"""The ``pair test`` sandbox: bubblewrap with the network denied (spec 0035 criteria 4, 5).

On Linux the script runs under ``bwrap`` in a new network namespace
(only ``lo``), a new PID namespace with its own ``/proc``, a new
session, and ``--die-with-parent``. The host filesystem, devices and
user id are kept (the GPUs stay visible), except that the archive root
is bind-mounted read-only and each daemon socket of :mod:`.masks` is
hidden. :func:`open_sandbox` refuses at exit 3 off Linux, without
``bwrap``, or when the probe (:mod:`.probe`), run in the same sandbox,
sees anything but ``lo`` or reaches a masked socket. It never falls
back to running unsandboxed.

Provenance (spec 0035 ``## External references``): bubblewrap's man
page source, https://github.com/containers/bubblewrap/blob/main/bwrap.xml
(raw: https://raw.githubusercontent.com/containers/bubblewrap/main/bwrap.xml),
retrieved 2026-12-11. bubblewrap is LGPL-2.0-or-later (SPDX line of
``bubblewrap.c``; ``COPYING`` holds the LGPL 2.1 text). Consulted only:
``bwrap`` is invoked as an external program and nothing is copied from
it. The page confirms the spellings used here: ``--dev-bind SRC DEST``,
``--ro-bind SRC DEST``, ``--tmpfs DEST``, ``--proc DEST``,
``--unshare-net``, ``--unshare-pid``, ``--new-session``,
``--die-with-parent``, ``--chdir DIR`` and ``--version``, and that
filesystem options apply in command-line order, so a later mount sits
on top of an earlier one (the host bind first, then the read-only
archive, then the masks). ``--json-status-fd FD`` writes JSON lines
to ``FD``: an object with a ``child-pid`` member once the child has
started inside the sandbox, one with an ``exit-code`` member when it
exits, then closes ``FD``; readers ignore members and objects they do
not understand (re-read 2026-12-11). The probe and the real run both
ask for it (:mod:`.status_fd`), so a sandbox that failed to start is
told from a script that exited 1: ``child-pid`` comes before the
mounts, so the ``exit-code`` line is the evidence the command ran
(checked with bwrap 0.11.1, 2026-12-11).
"""

import os
import shutil
import subprocess
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from llm_preserver.render import clean_text
from llm_preserver.sources.errors import SourceEnvError

from .masks import Mask, socket_masks
from .probe import PROBE_CODE, judge_probe
from .status_fd import StatusChannel, parse_status

MECHANISM = "bwrap"
PROBE_TIMEOUT_SECONDS = 60
_STATUS_LIMIT = 64 * 1024

_getuid: Callable[[], int] | None = getattr(os, "getuid", None)

Runner = Callable[..., "subprocess.CompletedProcess[str]"]
"""``subprocess.run``, called with ``capture_output=True, text=True``."""


class Sandbox(Protocol):
    """What runs the script: how it is isolated, and the argv that runs it.

    A sandbox whose :attr:`reports_start` is true is given a
    ``status_fd`` by the run and must write bwrap's ``exit-code`` line to
    it when the script exits (:mod:`.status_fd`); a run that ends on its
    own without that line is a sandbox that never started the script.
    Any ``child-pid`` line is informational and not read. A sandbox
    whose flag is false is called with ``command`` and ``cwd`` only.
    """

    @property
    def isolation(self) -> Mapping[str, str]:
        """``{"mechanism": ..., "version": ...}``, copied into the result."""
        ...

    @property
    def reports_start(self) -> bool:
        """Whether :meth:`wrap` takes a ``status_fd`` that reports the child's exit code."""
        ...

    def wrap(self, command: list[str], cwd: Path, status_fd: int | None = None) -> list[str]:
        """The argv that runs ``command`` in the sandbox with ``cwd`` as its directory."""
        ...


@dataclass(frozen=True)
class BwrapSandbox:
    """A probed bubblewrap sandbox for one archive.

    Attributes:
        bwrap: The ``bwrap`` executable.
        version: Its version, from ``bwrap --version``.
        archive: The archive root, bind-mounted read-only.
        masks: The daemon sockets and directories hidden inside.
    """

    bwrap: str
    version: str
    archive: Path
    masks: tuple[Mask, ...]

    @property
    def isolation(self) -> Mapping[str, str]:
        """``{"mechanism": "bwrap", "version": <version>}``."""
        return {"mechanism": MECHANISM, "version": self.version}

    @property
    def reports_start(self) -> bool:
        """Always true: ``bwrap --json-status-fd`` reports the child's exit code."""
        return True

    def wrap(self, command: list[str], cwd: Path, status_fd: int | None = None) -> list[str]:
        """The ``bwrap`` argv that runs ``command`` in ``cwd``, reporting to ``status_fd``."""
        return bwrap_argv(
            command,
            cwd=cwd,
            archive=self.archive,
            masks=self.masks,
            bwrap=self.bwrap,
            status_fd=status_fd,
        )


def bwrap_argv(
    command: Sequence[str],
    *,
    cwd: str | Path,
    archive: str | Path,
    masks: Sequence[Mask],
    bwrap: str,
    status_fd: int | None = None,
) -> list[str]:
    """The ``bwrap`` command line, the command after a ``--``.

    Mount order matters (later mounts sit on top): the host root with
    devices, the archive read-only, each mask, then a fresh ``/proc``
    for the new PID namespace. With ``status_fd``, ``bwrap`` writes its
    ``--json-status-fd`` lines there.
    """
    archive_text = os.fspath(archive)
    argv = [bwrap, "--dev-bind", "/", "/", "--ro-bind", archive_text, archive_text]
    for mask in masks:
        if mask.kind == "socket":
            argv += ["--ro-bind", "/dev/null", mask.path]
        else:
            argv += ["--tmpfs", mask.path]
    argv += ["--proc", "/proc", "--unshare-net", "--unshare-pid", "--new-session"]
    argv += ["--die-with-parent"]
    if status_fd is not None:
        argv += ["--json-status-fd", str(status_fd)]
    argv += ["--chdir", os.fspath(cwd), "--", *command]
    return argv


def open_sandbox(
    archive: Path,
    *,
    system: str = sys.platform,
    which: Callable[[str], str | None] = shutil.which,
    run: Runner = subprocess.run,
) -> Sandbox:
    """Find ``bwrap``, probe the sandbox, and return it.

    Args:
        archive: The archive root (absolute); read-only inside.
        system: ``sys.platform``; anything but Linux is refused.
        which: Finds ``bwrap`` on ``PATH``.
        run: Runs ``bwrap --version`` and the probe (``subprocess.run``);
            the probe call adds ``pass_fds=(fd,)``, the status fd also
            named after ``--json-status-fd`` in its argv.

    Returns:
        A sandbox whose probe ran (bwrap reported its ``exit-code``) and
        saw only ``lo`` and no reachable socket.

    Raises:
        SourceEnvError: Not Linux, no ``bwrap``, ``bwrap`` unusable, the
            probe never ran, or the probe failed (exit 3); nothing has run.
    """
    if not system.startswith("linux"):
        raise SourceEnvError(
            f"pair test runs only on Linux, under bubblewrap; this platform is {system}"
        )
    bwrap = which("bwrap")
    if bwrap is None:
        raise SourceEnvError("bwrap is not installed; install bubblewrap to run pair test")
    version = _version(bwrap, run)
    uid = _getuid() if _getuid is not None else 0
    masks = tuple(socket_masks(os.environ, uid, os.path.exists))
    sandbox = BwrapSandbox(bwrap=bwrap, version=version, archive=archive, masks=masks)
    _probe(sandbox, run)
    return sandbox


def _version(bwrap: str, run: Runner) -> str:
    done = _call(run, [bwrap, "--version"], "bwrap --version")
    words = (done.stdout or "").split()
    if done.returncode != 0 or not words:
        raise SourceEnvError(f"bwrap --version failed: {_cause(done)}")
    return words[-1]


def _probe(sandbox: BwrapSandbox, run: Runner) -> None:
    sockets = [mask.path for mask in sandbox.masks if mask.kind == "socket"]
    command = [sys.executable, "-I", "-c", PROBE_CODE, *sockets]
    try:
        channel = StatusChannel()
    except OSError as exc:
        raise SourceEnvError(f"cannot run the sandbox probe: {exc.strerror or exc}") from exc
    try:
        argv = sandbox.wrap(command, Path("/"), status_fd=channel.write_fd)
        done = _call(run, argv, "the sandbox probe", pass_fds=(channel.write_fd,))
    finally:
        said = channel.read_after_exit(_STATUS_LIMIT)
    if parse_status(said).exit_code is None:
        raise SourceEnvError(
            f"the bwrap sandbox did not start: {_cause(done)}; "
            "bwrap sent no exit-code status, so the probe never ran"
        )
    if done.returncode != 0:
        raise SourceEnvError(f"the sandbox probe failed, so nothing ran: {_cause(done)}")
    problems = judge_probe(done.stdout or "")
    if problems:
        raise SourceEnvError("the sandbox probe failed, so nothing ran: " + "; ".join(problems))


def _call(
    run: Runner, argv: list[str], what: str, *, pass_fds: tuple[int, ...] = ()
) -> "subprocess.CompletedProcess[str]":
    extra = {"pass_fds": pass_fds} if pass_fds else {}
    try:
        return run(
            argv,
            capture_output=True,
            text=True,
            timeout=PROBE_TIMEOUT_SECONDS,
            check=False,
            **extra,
        )
    except subprocess.TimeoutExpired as exc:
        raise SourceEnvError(f"{what} did not finish in {PROBE_TIMEOUT_SECONDS} seconds") from exc
    except OSError as exc:
        raise SourceEnvError(f"cannot run {what}: {exc.strerror or exc}") from exc


def _cause(done: "subprocess.CompletedProcess[str]") -> str:
    text = (done.stderr or "").strip() or f"exit status {done.returncode}"
    return clean_text(text, single_line=True)[:500]
