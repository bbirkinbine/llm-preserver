"""The engine-source section of ``verify``'s output (spec 0031 criterion 8).

Runs after the model audit on a whole-archive verify (never under
``--repo`` or ``--staging``) and only when the archive has a
``sources/`` directory, so an archive without one prints exactly what it
printed before. Each declared repo's outcome streams as it completes,
naming the repo and, for a pin problem, the pin.

Exit-code contribution: 5 when any source has a problem; else 3 when a
repo could not be checked (git missing, too old, or timed out: each
such repo is named, and the others are still checked); 1 when the
sources cannot be read at all (an unreadable or newer
``sources.json``); else 0.
Undeclared repo directories are listed but, like unrecorded files in a
model directory, never change the exit code: nothing declared is
damaged, and they are left for the human to inspect. The same holds for
a pin ref ``sources.json`` does not record (printed with the ``sources
pin`` that records it) and a recorded pin with unresolved submodule
links (one line each).
"""

import os
import shlex
from pathlib import Path

import typer

from llm_preserver.render import clean_text
from llm_preserver.sources.errors import SourceError
from llm_preserver.sources.refs import PIN_PREFIX
from llm_preserver.sources.store import sources_root
from llm_preserver.verify.sources import SourceCheck, SourcesReport, verify_sources


def has_sources(path: Path) -> bool:
    """True when the archive at ``path`` has a ``sources/`` directory."""
    return os.path.lexists(sources_root(path))


def run_source_checks(path: Path, quick: bool) -> int:
    """Check the archive's sources and print the results.

    Returns:
        The exit code the source checks call for: 5 if any repo has a
        problem, else 3 if any repo could not be checked, else 0; or
        the refusal's own code (1) when the sources cannot be read.

    Raises:
        typer.Exit: Ctrl-C during the checks (exit 130).
    """
    try:
        report = verify_sources(path, quick=quick, on_repo=lambda check: _echo_repo(check, path))
    except SourceError as exc:
        _echo(f"error: sources not checked: {exc}", err=True)
        return exc.exit_code
    except KeyboardInterrupt:
        typer.echo("interrupted — source checks incomplete", err=True)
        raise typer.Exit(code=130) from None
    if not report.present:
        return 0
    _echo(_summary(report))
    if quick:
        _echo("quick check: git fsck was skipped for sources (pins were checked)")
    for undeclared in report.undeclared:
        _echo(f"undeclared (not in sources.json, left in place): {undeclared}")
    if report.problems:
        return 5
    return 3 if report.unchecked else 0


def _echo_repo(check: SourceCheck, archive: Path) -> None:
    verdicts = [f"{len(check.problems)} problem(s)"] if check.problems else []
    if check.unchecked:
        verdicts.append("not fully checked")
    verdict = ", ".join(verdicts) or "intact"
    _echo(f"source {check.url}  {verdict} ({check.pins} pin(s))")
    for problem in check.problems:
        where = f"pin {problem.pin}: " if problem.pin is not None else ""
        _echo(f"  {where}{problem.detail}")
    for reason in check.unchecked:
        _echo(f"  not checked: {reason}")
    for sha in check.unrecorded_pins:
        record = shlex.join(["llm-preserver", "sources", "pin", check.url, sha, str(archive)])
        _echo(
            f"  pin ref {PIN_PREFIX}{sha} is not recorded in sources.json "
            f"(an interrupted pin?); to finish it: {record}"
        )
    for sha, count in check.partial_pins:
        _echo(
            f"  pin {sha}: closure incomplete, {count} unresolved submodule link(s) "
            "(see 'sources list')"
        )


def _summary(report: SourcesReport) -> str:
    total = len(report.repos)
    damaged = sum(1 for repo in report.repos if repo.problems)
    unchecked = sum(1 for repo in report.unchecked if not repo.problems)
    summary = f"{total} source(s): {total - damaged - unchecked} intact"
    if damaged:
        summary += f", {damaged} with problems"
    if unchecked:
        summary += f", {unchecked} not fully checked"
    if report.undeclared:
        summary += f"; {len(report.undeclared)} undeclared repo director(ies)"
    return summary


def _echo(text: str, *, err: bool = False) -> None:
    typer.echo(clean_text(text, single_line=True), err=err)
