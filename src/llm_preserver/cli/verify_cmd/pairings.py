"""The pairings section of ``verify``'s output (spec 0033 criteria 8, 10).

Runs after the model audit and the engine-source section, on a
whole-archive verify and under ``--repo`` (then only for pairings keyed
by that model), and with or without ``--quick``: no pairing check
hashes payload bytes. An archive without ``pairings/``, or a ``--repo``
model with no pairings, prints nothing here.

One line per pairing names its model id and pairing id, then one
indented line per problem, and one ``note:`` line per replaced file
whose pinned bytes a superseded copy still holds (not a problem), and one
``advisory:`` line per shard set the pairing names only in part (spec
0042).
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
from collections.abc import Callable
from pathlib import Path

import typer

from llm_preserver.cli.shard_text import partly_paired_lines
from llm_preserver.cli.verify_cmd.section import Section
from llm_preserver.pairings.index import PairingIndex, scan_pairings
from llm_preserver.pairings.paths import pairings_root
from llm_preserver.render import clean_text
from llm_preserver.sources.errors import SourceError
from llm_preserver.verify.pairings import PairingCheck, PairingsReport, verify_pairings


def has_pairings(path: Path) -> bool:
    """True when the archive at ``path`` has a ``pairings/`` directory."""
    return os.path.lexists(pairings_root(path))


def index_pairings(path: Path) -> PairingIndex | None:
    """Every pairing, so a partial shard set can name the one using it (spec 0043).

    None when ``pairings/`` cannot be walked: :func:`check_pairings` reports
    that itself, and the models are checked all the same.
    """
    try:
        return scan_pairings(path)
    except (SourceError, OSError):
        return None


def check_pairings(
    path: Path, model_id: str | None, on_pairing: Callable[[PairingCheck], None]
) -> Section[PairingsReport]:
    """Check the archive's pairings (or ``model_id``'s); prints nothing.

    Args:
        path: The archive root.
        model_id: Check only pairings keyed by this model (``--repo``).
        on_pairing: Called with each pairing's outcome as it completes.

    Returns:
        The report with the exit code it calls for (see the module
        docstring), or the refusal's own code (1) when the pairings
        cannot be read at all.
    """
    try:
        report = verify_pairings(path, model_id=model_id, on_pairing=on_pairing)
    except SourceError as exc:
        return Section(None, str(exc), exc.exit_code)
    if any(check.problems for check in report.pairings):
        return Section(report, None, 5)
    if any(check.unchecked for check in report.pairings):
        return Section(report, None, 3)
    return Section(report, None, 1 if any(check.newer for check in report.pairings) else 0)


def print_pairings(section: Section[PairingsReport]) -> None:
    """Print the summary and one block per pairing; nothing when there are none."""
    if section.report is None:
        _echo(f"error: pairings not checked: {section.error}", err=True)
        return
    if not section.report.pairings:
        return
    _echo(pairings_summary(section.report))
    for check in section.report.pairings:
        _echo_pairing(check)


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
        _echo(f"  {problem.text}")
    for reason in check.unchecked:
        _echo(f"  not checked: {reason}")
    for note in check.notes:
        _echo(f"  note: {note}")
    if check.partly_paired is not None:
        for line in partly_paired_lines(check.partly_paired.sets):
            _echo(f"  {line}")


def pairings_summary(report: PairingsReport) -> str:
    """The section's one-line summary."""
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
