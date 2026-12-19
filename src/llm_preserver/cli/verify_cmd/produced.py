"""The produced-versions section of ``verify``'s output (spec 0036 criterion 18).

Runs after the model audit, on a whole-archive verify and under
``--repo @NAMESPACE/NAME`` (then only for that id's versions); a hub
``--repo`` skips it. An archive without produced versions prints
nothing here.

One line per version names ``@NAMESPACE/NAME v<N>`` and its verdict,
then one indented line per problem, and one ``note:`` line per replaced
input whose pinned bytes a superseded copy still holds, and one
``advisory:`` line per weight set lacking shards (spec 0041), then one line
per stray under an ``@`` namespace, and one ``note:`` line per OS
metadata file (``.DS_Store``, ``Thumbs.db``, ``._*``) inside a version
or loose under ``@``, which is not drift. Exit-code contribution, as for
pairings: 5 when any version has a problem or there is any stray (any
finding inside the ``@`` tree is drift, since a version never changes);
else 3 when a tool commit could not be checked (git missing or timed
out) or a recipe input's version needs a newer reader (spec 0038
criterion 10); else 1 when a version needs a newer reader (reported, not
checked); else 0.
"""

from collections.abc import Callable
from pathlib import Path

import typer

from llm_preserver.archive import PRODUCED_PREFIX
from llm_preserver.cli.read_result import ReadStop
from llm_preserver.cli.shard_text import advisory_lines
from llm_preserver.cli.verify_cmd.section import Section
from llm_preserver.pairings.index import PairingIndex
from llm_preserver.produced.ids import ProducedId, produced_ids
from llm_preserver.produced.walk import produced_strays
from llm_preserver.render import clean_text
from llm_preserver.sources.errors import SourceError
from llm_preserver.verify.models import ProgressEvents
from llm_preserver.verify.produced import ProducedReport, VersionCheck, verify_produced

NEWER_VERDICT = "newer than this tool, not checked (upgrade llm-preserver to check it)"


def produced_scope(model: str | None) -> ProducedId | None:
    """The ``--repo`` value as a produced id, or None for a hub id or no ``--repo``.

    Raises:
        ReadStop: Exit 1 for an ``@`` value that is not a valid
            produced id, as a malformed hub id is.
    """
    if model is None or not model.startswith(PRODUCED_PREFIX):
        return None
    try:
        return ProducedId.parse(model)
    except ValueError as exc:
        raise ReadStop(f"{exc}, got {model!r}") from exc


def has_produced(path: Path, model: str | None, scope: ProducedId | None) -> bool:
    """True when the run has produced versions (or strays under ``@``) to check.

    A hub ``--repo`` has none; an ``@`` ``--repo`` has them when the id
    is archived, spelled exactly.
    """
    if model is not None and scope is None:
        return False
    try:
        ids = produced_ids(path)
        if scope is None:
            return bool(ids) or bool(produced_strays(path))
    except OSError:
        return False
    return scope in ids


def check_produced(
    path: Path,
    scope: ProducedId | None,
    quick: bool,
    events: ProgressEvents,
    on_version: Callable[[VersionCheck], None],
) -> Section[ProducedReport]:
    """Check the archive's produced versions (or ``scope``'s); prints nothing.

    Args:
        path: The archive root.
        scope: Check only this id's versions (``--repo``).
        quick: Outputs by existence and size only.
        events: Live-progress hooks for output hashing.
        on_version: Called with each version's outcome as it completes.

    Returns:
        The report with the exit code it calls for (see the module
        docstring), or the refusal's own code (1) when ``sources.json``
        cannot be read.
    """
    try:
        report = verify_produced(
            path, produced_id=scope, quick=quick, events=events, on_version=on_version
        )
    except SourceError as exc:
        return Section(None, str(exc), exc.exit_code)
    if report.strays or any(check.problems for check in report.versions):
        return Section(report, None, 5)
    if any(check.unchecked for check in report.versions):
        return Section(report, None, 3)
    return Section(report, None, 1 if any(check.newer for check in report.versions) else 0)


def print_produced(section: Section[ProducedReport], index: PairingIndex | None) -> None:
    """Print the summary, one block per version, then strays and OS metadata files."""
    report = section.report
    if report is None:
        _echo(f"error: produced versions not checked: {section.error}", err=True)
        return
    if not report.versions and not report.strays and not report.metadata:
        return
    _echo(produced_summary(report))
    for check in report.versions:
        _echo_version(check, index)
    for stray in report.strays:
        _echo(f"models/{stray}  not a produced id or version directory (drift)")
    for found in report.metadata:
        _echo(f"note: models/{found}  an OS metadata file (not drift)")


def _echo_version(check: VersionCheck, index: PairingIndex | None) -> None:
    if check.newer:
        verdict = NEWER_VERDICT
    else:
        verdicts = [f"{len(check.problems)} problem(s)"] if check.problems else []
        if check.unchecked:
            verdicts.append("not fully checked")
        verdict = ", ".join(verdicts) or "intact"
    _echo(f"{check.id} v{check.version}  {verdict}")
    for problem in check.problems:
        _echo(f"  {problem.text}")
    for reason in check.unchecked:
        _echo(f"  not checked: {reason}")
    for note in check.notes:
        _echo(f"  note: {note}")
    for line in advisory_lines(check.shard_sets, index, f"{check.id}/v{check.version}"):
        _echo(line)


def produced_summary(report: ProducedReport) -> str:
    """The section's one-line summary."""
    checks = report.versions
    damaged = sum(1 for check in checks if check.problems)
    newer = sum(1 for check in checks if check.newer)
    unchecked = sum(1 for check in checks if check.unchecked and not check.problems)
    intact = len(checks) - damaged - newer - unchecked
    summary = f"{len(checks)} produced version(s): {intact} intact"
    if damaged:
        summary += f", {damaged} with problems"
    if unchecked:
        summary += f", {unchecked} not fully checked"
    if newer:
        summary += f", {newer} newer than this tool"
    if report.strays:
        summary += f"; {len(report.strays)} stray path(s) under @ namespaces"
    return summary


def _echo(text: str, *, err: bool = False) -> None:
    typer.echo(clean_text(text, single_line=True), err=err)
