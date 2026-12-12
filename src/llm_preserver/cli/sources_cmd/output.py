"""Shared plumbing for the ``sources`` commands: one result, two renderers.

Each command builds an :class:`Outcome`; :func:`run_command` turns it
(or a :class:`SourceError`) into one :class:`CommandResult` and renders
that either as the ADR 0005 ``--json`` envelope on stdout or as human
text. Exit codes are the same either way; SIGTERM, SIGHUP, Ctrl-C, and
a stray ``OSError`` each still end in one envelope. Progress goes to stderr: JSON
lines under ``--json``, one plain line each otherwise. Every string is
scrubbed of URL userinfo and terminal control characters on the way out.
"""

import signal
from collections.abc import Callable
from dataclasses import dataclass, field

import typer

from llm_preserver.cli.pull_exec.termination import Terminated, unwind_on_termination
from llm_preserver.envelope import CommandResult, NextCommand, event_line, redact_userinfo
from llm_preserver.render import clean_text
from llm_preserver.sources.errors import SourceError
from llm_preserver.sources.urls import UrlPolicy

sources_app = typer.Typer(
    name="sources",
    help="Keep engine source repos (bare git) inside the archive.",
    no_args_is_help=True,
    context_settings={"help_option_names": ["-h", "--help"]},
)

EventSink = Callable[[str, dict[str, object]], None]


@dataclass
class Outcome:
    """What a command did, before rendering.

    Attributes:
        message: The one-line summary (the envelope's ``message``).
        data: The envelope's ``data``.
        lines: Extra human-only detail lines, printed after the message.
        exit_code: The process exit code.
        next_steps: Follow-up commands (the envelope's ``next``).
    """

    message: str
    data: dict[str, object] = field(default_factory=dict)
    lines: list[str] = field(default_factory=list)
    exit_code: int = 0
    next_steps: list[NextCommand] = field(default_factory=list)


def current_policy() -> UrlPolicy:
    """The URL policy, read from the package at call time (the test seam)."""
    from llm_preserver.cli import sources_cmd

    return sources_cmd.URL_POLICY


def event_sink(json_mode: bool) -> EventSink:
    """A stderr sink for progress events: JSON lines or plain lines."""

    def emit(event: str, fields: dict[str, object]) -> None:
        if json_mode:
            typer.echo(event_line(event, fields), err=True)
            return
        url = str(fields.get("url", ""))
        path = str(fields.get("path", ""))
        text = {
            "fetch-start": f"fetching {url} ...",
            "fetch-end": f"fetched {url}",
            "output-copy": f"copying {path} ...",
            "output-hash": f"hashing {path} ...",
        }.get(event, event)
        typer.echo(_clean(text), err=True)

    return emit


INTERRUPTED = "nothing after the last fetch ran"
"""What an interrupted ``sources`` command says it left undone."""


def run_command(
    schema: str,
    json_mode: bool,
    body: Callable[[], Outcome],
    *,
    interrupted: str | Callable[[], str] = INTERRUPTED,
) -> None:
    """Run ``body`` and render its outcome; raise ``typer.Exit`` on failure.

    Args:
        schema: The envelope's ``schema`` (``llm-preserver.sources.<sub>/1``).
        json_mode: Render the ``--json`` envelope instead of human text.
        body: Builds the outcome; may raise :class:`SourceError`.
        interrupted: What an interrupt or signal left undone, after
            ``interrupted;`` or ``stopped by SIG...;`` in the message;
            a callable is asked only once the run has stopped, for a
            command whose answer depends on how far it got.

    SIGTERM and SIGHUP unwind ``body`` like Ctrl-C (git's process group
    is killed, claims are released) and exit ``128 + signal``. An
    ``OSError`` nothing translated is a local-environment fault (exit
    3); either way exactly one envelope is written.
    """
    try:
        with unwind_on_termination():
            outcome = body()
    except SourceError as exc:
        outcome = Outcome(message=str(exc), exit_code=exc.exit_code, next_steps=exc.next_steps)
    except Terminated as exc:
        # Raised by SIGTERM/SIGHUP; git's process group is already killed
        # and every claim released on the way out (like Ctrl-C).
        name = signal.Signals(exc.signum).name
        outcome = Outcome(
            message=f"stopped by {name}; {_undone(interrupted)}",
            exit_code=128 + exc.signum,
        )
    except KeyboardInterrupt:
        outcome = Outcome(message=f"interrupted; {_undone(interrupted)}", exit_code=130)
    except OSError as exc:
        where = f" at {exc.filename}" if exc.filename else ""
        outcome = Outcome(
            message=f"cannot use the archive{where}: {exc.strerror or exc}", exit_code=3
        )
    result = CommandResult(
        schema=schema,
        exit_code=outcome.exit_code,
        message=outcome.message,
        data=outcome.data,
        next=outcome.next_steps,
    )
    if json_mode:
        typer.echo(result.to_json())
    else:
        _render_human(result, outcome.lines)
    if result.exit_code:
        raise typer.Exit(code=result.exit_code)


def _undone(interrupted: str | Callable[[], str]) -> str:
    """What an interrupted command says it left undone."""
    return interrupted() if callable(interrupted) else interrupted


def _render_human(result: CommandResult, lines: list[str]) -> None:
    err = not result.ok
    typer.echo(_clean(f"error: {result.message}" if err else result.message), err=err)
    for line in lines:
        typer.echo(_clean(line), err=err)
    for step in result.next:
        typer.echo(_clean(f"next: {step.shell}  ({step.why})"), err=err)


def _clean(text: str) -> str:
    return clean_text(redact_userinfo(text), single_line=True)
