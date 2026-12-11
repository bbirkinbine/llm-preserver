"""Run the wrapped script once and capture its output (spec 0035 criterion 7).

The script runs in its own process group (``start_new_session``), with
stdin from ``/dev/null``. Two threads drain stdout and stderr so a
chatty script never blocks on a full pipe: stdout is kept up to
:data:`MAX_STDOUT_BYTES` (past that, ``stdout_overflow`` is set), and
each stream's last :data:`TAIL_BYTES` are kept for the result file.

When the run ends, by any route, the whole process group is killed with
SIGKILL: at the timeout, after a normal exit (a server the script left
running), and on Ctrl-C, SIGTERM or SIGHUP before the exception
propagates (the ``sources/git.py::_run`` pattern). Under ``bwrap`` the
group holds ``bwrap`` itself, whose death ends the PID namespace and
every process in it, ``setsid`` ones included.

Given a :class:`~.status_fd.StatusChannel`, the run hands its write end
to the child (``pass_fds``) and drains its read end like the two
streams, into :attr:`RunOutcome.status_text`, for the caller to judge
whether the sandbox started.
"""

import os
import signal
import subprocess
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import IO

from .status_fd import StatusChannel

MAX_STDOUT_BYTES = 16 * 1024 * 1024
"""stdout is matched in full up to this size."""

TAIL_BYTES = 64 * 1024
"""How much of each stream's end the result keeps."""

_CHUNK = 64 * 1024
_DRAIN_JOIN_SECONDS = 10.0

_killpg: Callable[[int, int], None] | None = getattr(os, "killpg", None)


@dataclass(frozen=True)
class RunOutcome:
    """How the script's run ended.

    Attributes:
        exit_code: The exit status in shell encoding (128 + N for a
            signal); None when the run timed out.
        timed_out: Still running at the timeout, and killed.
        stdout: stdout decoded as UTF-8 (undecodable bytes replaced),
            at most :data:`MAX_STDOUT_BYTES` of it.
        stdout_overflow: stdout was longer than :data:`MAX_STDOUT_BYTES`.
        stdout_tail: The last :data:`TAIL_BYTES` of stdout, decoded.
        stderr_tail: The last :data:`TAIL_BYTES` of stderr, decoded.
        status_text: What the child wrote to the status channel (at most
            :data:`TAIL_BYTES`); None when no channel was given.
    """

    exit_code: int | None
    timed_out: bool
    stdout: str
    stdout_overflow: bool
    stdout_tail: str
    stderr_tail: str
    status_text: str | None = None


@dataclass
class _Capture:
    """One drained stream: a kept prefix up to ``limit`` and a rolling tail."""

    limit: int
    kept: bytearray = field(default_factory=bytearray)
    tail: bytearray = field(default_factory=bytearray)
    overflow: bool = False

    def drain(self, stream: IO[bytes] | None) -> None:
        """Read ``stream`` to its end, then close it."""
        if stream is None:
            return
        with stream:
            while chunk := os.read(stream.fileno(), _CHUNK):
                room = self.limit - len(self.kept)
                if len(chunk) > room:
                    self.overflow = True
                self.kept += chunk[: max(room, 0)]
                self.tail += chunk
                del self.tail[:-TAIL_BYTES]


def run_script(
    argv: list[str],
    cwd: Path,
    env: Mapping[str, str],
    timeout: float,
    status: StatusChannel | None = None,
) -> RunOutcome:
    """Run ``argv`` once in ``cwd``; stop it at ``timeout`` seconds.

    Args:
        argv: The sandbox-wrapped command.
        cwd: The working directory (also set inside the sandbox).
        env: The full environment the script inherits.
        timeout: Seconds before the process group is killed.
        status: A status channel whose write end ``argv`` names; both of
            its ends are closed by the time this returns or raises.

    Returns:
        The exit status (or timeout) and the captured output.

    Raises:
        OSError: The command could not be started.
        BaseException: Whatever interrupted the wait (Ctrl-C, a
            termination signal), after the process group is killed.
    """
    status_stream = None if status is None else os.fdopen(status.read_fd, "rb", buffering=0)
    try:
        process = subprocess.Popen(  # noqa: S603 - argv list built by the sandbox
            argv,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            cwd=cwd,
            env=dict(env),
            start_new_session=True,
            pass_fds=() if status is None else (status.write_fd,),
        )
    except BaseException:
        if status_stream is not None:
            status_stream.close()
        raise
    finally:
        if status is not None:
            status.close_write()  # the child holds its own copy now
    out, err, said = _Capture(MAX_STDOUT_BYTES), _Capture(0), _Capture(TAIL_BYTES)
    threads = [_drainer(out, process.stdout), _drainer(err, process.stderr)]
    if status_stream is not None:
        threads.append(_drainer(said, status_stream))
    timed_out = False
    try:
        try:
            process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            timed_out = True
    finally:
        # Every route ends the group: the timeout, a normal exit that left
        # children behind, and Ctrl-C/SIGTERM/SIGHUP (re-raised by finally).
        _kill_group(process)
    for thread in threads:
        thread.join(_DRAIN_JOIN_SECONDS)
    return RunOutcome(
        exit_code=None if timed_out else _shell_status(process.returncode),
        timed_out=timed_out,
        stdout=bytes(out.kept).decode("utf-8", errors="replace"),
        stdout_overflow=out.overflow,
        stdout_tail=bytes(out.tail).decode("utf-8", errors="replace"),
        stderr_tail=bytes(err.tail).decode("utf-8", errors="replace"),
        status_text=None if status is None else bytes(said.kept).decode("utf-8", errors="replace"),
    )


def _drainer(capture: _Capture, stream: IO[bytes] | None) -> threading.Thread:
    thread = threading.Thread(target=capture.drain, args=(stream,), daemon=True)
    thread.start()
    return thread


def _kill_group(process: "subprocess.Popen[bytes]") -> None:
    try:
        if _killpg is not None:
            _killpg(process.pid, signal.SIGKILL)
        else:  # pragma: no cover - POSIX always has killpg
            process.kill()
    except OSError:
        pass  # the group is already gone
    process.wait()


def _shell_status(returncode: int) -> int:
    """``Popen.returncode`` in shell encoding: -N (killed by signal N) becomes 128 + N."""
    return 128 - returncode if returncode < 0 else returncode
