"""How ``status``, ``show`` and ``verify`` end: one result, as text or one JSON envelope.

These three printed as they went long before ADR 0005, and their text is
pinned, so they cannot use ``sources_cmd.output.run_command`` (it prints
``error:`` on every nonzero exit, which a drifted ``verify`` never did).
:func:`run_read` runs a command's body. In text mode the body has already
printed, and only a :class:`ReadStop` is left to say. Under ``--json`` the
body prints nothing on stdout, and whatever ends it (a result, a stop, a
signal, a file it could not read) becomes exactly one envelope with the
exit code the text run would have given (spec 0041 criterion 12).
"""

import os
import signal
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import typer

from llm_preserver.archive_marker import ArchiveError
from llm_preserver.cli.pull_exec.termination import Terminated, unwind_on_termination
from llm_preserver.envelope import CommandResult, NextCommand, event_line
from llm_preserver.render import clean_text
from llm_preserver.sources.errors import SourceError


@dataclass
class ReadResult:
    """What a read command found.

    Attributes:
        message: The envelope's one-line summary; unused in text mode.
        data: The envelope's ``data``.
        exit_code: The process exit code.
        next_steps: The envelope's ``next``.
    """

    message: str = ""
    data: dict[str, object] = field(default_factory=dict)
    exit_code: int = 0
    next_steps: list[NextCommand] = field(default_factory=list)


class ReadStop(Exception):
    """A read command cannot go on.

    Attributes:
        message: One line saying why.
        exit_code: The process exit code.
        prefix: What text mode prints before ``message``.
        lines: Further text-mode lines, such as the ids that do exist.
        data: The envelope's ``data``.
        next_steps: The envelope's ``next``.
    """

    def __init__(
        self,
        message: str,
        *,
        exit_code: int = 1,
        prefix: str = "error: ",
        lines: list[str] | None = None,
        data: dict[str, object] | None = None,
        next_steps: list[NextCommand] | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.exit_code = exit_code
        self.prefix = prefix
        self.lines = lines or []
        self.data = data or {}
        self.next_steps = next_steps or []

    def to_exit(self) -> typer.Exit:
        """Print the stop on stderr and return the ``typer.Exit`` to raise."""
        typer.echo(self.prefix + clean_text(self.message, single_line=True), err=True)
        for line in self.lines:
            typer.echo(clean_text(line, single_line=True), err=True)
        return typer.Exit(code=self.exit_code)

    def result(self) -> ReadResult:
        """The same stop as a result, for the envelope."""
        return ReadResult(self.message, self.data, self.exit_code, self.next_steps)


def run_read(schema: str, json_mode: bool, body: Callable[[], ReadResult]) -> None:
    """Run ``body`` and end the command the way its mode calls for.

    Args:
        schema: The envelope's ``schema``.
        json_mode: Write the envelope; ``body`` must print nothing on stdout.
        body: The command. In text mode it prints its own report.

    Raises:
        typer.Exit: The result's or stop's nonzero exit code.
    """
    if json_mode:
        result = _guarded(body)
        envelope = CommandResult(
            schema=schema,
            exit_code=result.exit_code,
            message=clean_text(result.message, single_line=True),
            data=result.data,
            next=result.next_steps,
        )
        typer.echo(envelope.to_json())
    else:
        try:
            result = body()
        except ReadStop as stop:
            raise stop.to_exit() from stop
    if result.exit_code:
        raise typer.Exit(code=result.exit_code)


def _guarded(body: Callable[[], ReadResult]) -> ReadResult:
    """``body``'s result, with every way it can end early turned into one."""
    try:
        with unwind_on_termination():
            return body()
    except ReadStop as stop:
        return stop.result()
    except KeyboardInterrupt as exc:
        message, code = interruption(exc)
        return ReadResult(message, exit_code=code)
    except (ArchiveError, SourceError, OSError) as exc:
        # Text mode ends in a traceback here, which also exits 1.
        return ReadResult(f"cannot read the archive: {exc}", exit_code=1)


def interruption(exc: KeyboardInterrupt) -> tuple[str, int]:
    """How an interrupt reads, and its exit code: 130, or 128 + the signal."""
    if isinstance(exc, Terminated):
        return f"stopped by {signal.Signals(exc.signum).name}", 128 + exc.signum
    return "interrupted", 130


def echo_event(event: str, **fields: object) -> None:
    """One JSON line on stderr (ADR 0005 rule 2).

    A reader that closed stderr loses the events, never the run: the result
    goes to stdout.
    """
    try:
        typer.echo(event_line(event, fields), err=True)
    except BrokenPipeError:
        # Nobody will read it, and a failed flush at exit would change the
        # exit code, so what follows goes nowhere.
        sys.stderr = Path(os.devnull).open("w", encoding="utf-8")  # noqa: SIM115
