"""The pairings section of ``verify``'s output (spec 0033 criteria 8, 10).

Runs after the model audit and the engine-source section, on a
whole-archive verify and under ``--repo`` (then only for pairings keyed
by that model), and with or without ``--quick``: no pairing check
hashes payload bytes. An archive without ``pairings/``, or a ``--repo``
model with no pairings, prints nothing here.

One line per pairing names its model id and pairing id, then one
indented line per problem, and one ``note:`` line per replaced file
whose pinned bytes a superseded copy still holds (not a problem).
Exit-code contribution: 5 when any pairing has a problem (an
unparseable ``pairing.json`` included); else 3 when a commit or file
could not be checked (git missing or timed out; a produced file whose
version needs a newer reader, spec 0037); else 1 when a ``pairing.json``
is newer than this tool (reported, not checked, as for a newer
``sources.json``); else 0. An incomplete pin closure is shown
on the pairing's line as ``closure incomplete`` and never changes the
exit code.
"""

import os
from pathlib import Path

import typer

from llm_preserver.pairings.paths import pairings_root
from llm_preserver.render import clean_text
from llm_preserver.sources.errors import SourceError
from llm_preserver.verify.pairings import PairingCheck, PairingsReport, verify_pairings


def has_pairings(path: Path) -> bool:
    """True when the archive at ``path`` has a ``pairings/`` directory."""
    return os.path.lexists(pairings_root(path))


def run_pairing_checks(path: Path, model_id: str | None) -> int:
    """Check the archive's pairings (or ``model_id``'s) and print the results.

    Args:
        path: The archive root.
        model_id: Check only pairings keyed by this model (``--repo``).

    Returns:
        The exit code the pairing checks call for (see the module
        docstring), or the refusal's own code (1) when the pairings
        cannot be read at all.

    Raises:
        typer.Exit: Ctrl-C during the checks (exit 130).
    """
    try:
        report = verify_pairings(path, model_id=model_id)
    except SourceError as exc:
        _echo(f"error: pairings not checked: {exc}", err=True)
        return exc.exit_code
    except KeyboardInterrupt:
        typer.echo("interrupted — pairing checks incomplete", err=True)
        raise typer.Exit(code=130) from None
    if not report.pairings:
        return 0
    _echo(_summary(report))
    for check in report.pairings:
        _echo_pairing(check)
    if any(check.problems for check in report.pairings):
        return 5
    if any(check.unchecked for check in report.pairings):
        return 3
    return 1 if any(check.newer for check in report.pairings) else 0


def _echo_pairing(check: PairingCheck) -> None:
    if check.newer:
        verdicts = ["newer than this tool, not checked (upgrade llm-preserver to check it)"]
    else:
        verdicts = [f"{len(check.problems)} problem(s)"] if check.problems else []
        if check.unchecked:
            verdicts.append("not fully checked")
        verdicts = verdicts or ["intact"]
    if check.closure_incomplete:
        verdicts.append("closure incomplete (see 'sources list')")
    _echo(f"pairing {check.model_id} {check.id}  {', '.join(verdicts)}")
    for problem in check.problems:
        _echo(f"  {problem}")
    for reason in check.unchecked:
        _echo(f"  not checked: {reason}")
    for note in check.notes:
        _echo(f"  note: {note}")


def _summary(report: PairingsReport) -> str:
    checks = report.pairings
    damaged = sum(1 for check in checks if check.problems)
    newer = sum(1 for check in checks if check.newer)
    unchecked = sum(1 for check in checks if check.unchecked and not check.problems)
    partial = sum(1 for check in checks if check.closure_incomplete)
    summary = f"{len(checks)} pairing(s): {len(checks) - damaged - newer - unchecked} intact"
    if damaged:
        summary += f", {damaged} with problems"
    if unchecked:
        summary += f", {unchecked} not fully checked"
    if newer:
        summary += f", {newer} newer than this tool"
    if partial:
        summary += f"; {partial} with closure incomplete"
    return summary


def _echo(text: str, *, err: bool = False) -> None:
    typer.echo(clean_text(text, single_line=True), err=err)
