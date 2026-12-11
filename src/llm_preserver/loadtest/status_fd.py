"""bwrap's ``--json-status-fd`` channel: did the sandbox start? (spec 0035 criterion 4).

bwrap writes JSON lines to the status fd: an object with a ``child-pid``
member once it has started the child inside the sandbox, and one with
an ``exit-code`` member when the child exits, then closes the fd.
Readers must ignore members and objects they do not understand
(bwrap.xml, retrieved 2026-12-11; provenance in :mod:`.sandbox`).
Checked with bwrap 0.11.1 (2026-12-11): ``child-pid`` is written before
the mounts are made, so it comes even when setup then fails, and the
tool does not read it; only an ``exit-code`` line shows the command
ran. A run or probe that ended on its own without one is a sandbox
fault (exit 3), not a script that failed.

:class:`StatusChannel` is the pipe: the write end goes to ``bwrap``
through ``pass_fds``, and the tool reads the other end.
"""

import json
import os
from dataclasses import dataclass


@dataclass(frozen=True)
class StartStatus:
    """What the status lines said.

    Attributes:
        exit_code: The ``exit-code`` value (shell encoding); None when
            absent, so the command never ran or was killed with bwrap.
    """

    exit_code: int | None


def parse_status(text: str) -> StartStatus:
    """Read bwrap's status lines, ignoring anything not understood.

    Args:
        text: Everything bwrap wrote to the status fd.

    Returns:
        The first integer ``exit-code`` value found.
    """
    exit_code: int | None = None
    for line in text.splitlines():
        try:
            loaded = json.loads(line)
        except ValueError:
            continue
        if not isinstance(loaded, dict):
            continue
        if exit_code is None:
            exit_code = _integer(loaded.get("exit-code"))
    return StartStatus(exit_code=exit_code)


def _integer(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


class StatusChannel:
    """A pipe for ``--json-status-fd``: the child writes, the tool reads.

    Both ends are created non-inheritable (PEP 446); ``Popen`` hands the
    write end to the child through ``pass_fds``. Call
    :meth:`close_write` once the child has started, so the read end sees
    end-of-file when the child closes its copy. A caller that waits for
    the child itself (the probe) reads with :meth:`read_after_exit`.
    """

    def __init__(self) -> None:
        """Open the pipe."""
        self.read_fd, self.write_fd = os.pipe()
        self._write_open = True

    def close_write(self) -> None:
        """Close the tool's copy of the write end (idempotent)."""
        if self._write_open:
            self._write_open = False
            os.close(self.write_fd)

    def read_after_exit(self, limit: int) -> str:
        """Close both ends and return what was written, once the child has exited.

        The read never blocks: it stops at end-of-file, or at an empty
        pipe if a leftover process still holds the write end.

        Args:
            limit: The most bytes to read.

        Returns:
            The bytes written, decoded as UTF-8 (undecodable bytes replaced).
        """
        self.close_write()
        kept = bytearray()
        try:
            os.set_blocking(self.read_fd, False)
            while len(kept) < limit:
                chunk = os.read(self.read_fd, limit - len(kept))
                if not chunk:
                    break
                kept += chunk
        except BlockingIOError:
            pass  # nothing more is buffered
        finally:
            os.close(self.read_fd)
        return bytes(kept).decode("utf-8", errors="replace")
