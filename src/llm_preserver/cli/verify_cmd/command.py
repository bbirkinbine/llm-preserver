"""The verify command: argument surface over the audit core.

Read-only over payloads and records; the one write is the regenerable
``manifest-sha256.txt`` sidecar. Never touches the network. Exit codes
are the cron contract: 0 clean, 1 archive/usage (including an
``unmigrated`` layout, spec 0017, and an unreadable ``sources.json``),
2 unknown/ambiguous ``--repo``, 3 git missing for the source or
pairing checks, 5 drift (a model's, an engine source's, spec 0031, or a
pairing's, spec 0033, or a produced version's, spec 0036), 130
interrupted. A ``pairing.json`` or produced version newer than this tool
exits 1 unless something exits 5. ``--repo @NAMESPACE/NAME`` checks only
that id's produced versions. ``--json`` runs the same steps and ends with the
same exit code; only the output object differs (spec 0041).
"""

from pathlib import Path
from typing import Annotated

import typer

from llm_preserver.archive import ArchiveError, require_readable_archive
from llm_preserver.cli.app import ArchivePath, JsonOption, app
from llm_preserver.cli.model_errors import check_model_id, unknown_model, unknown_staging_model
from llm_preserver.cli.read_result import ReadResult, ReadStop, interruption, run_read
from llm_preserver.cli.repo_option import resolve_repo_alias
from llm_preserver.cli.verify_cmd.json_output import SCHEMA, JsonOutput
from llm_preserver.cli.verify_cmd.pairings import check_pairings, has_pairings, index_pairings
from llm_preserver.cli.verify_cmd.produced import check_produced, has_produced, produced_scope
from llm_preserver.cli.verify_cmd.render import _summary_line
from llm_preserver.cli.verify_cmd.sources import check_sources, has_sources
from llm_preserver.cli.verify_cmd.text_output import TextOutput
from llm_preserver.model_scan import StagingLeftover, staging_leftovers
from llm_preserver.verify import VerifyReport, verify_archive

_NOT_REWRITTEN = (
    "note: manifests not rewritten: this archive's schema is newer than this "
    "tool's, so the manifest-sha256.txt sidecars were left as they are"
)


@app.command()
def verify(
    path: ArchivePath,
    repo: Annotated[
        str | None,
        typer.Option(
            "--repo",
            help="Audit only this <owner>/<repo> instead of the whole archive.",
        ),
    ] = None,
    model: Annotated[
        str | None,
        typer.Option("--model", hidden=True),
    ] = None,
    quick: Annotated[
        bool,
        typer.Option(
            "--quick",
            help=(
                "Existence and size checks only — no hashing, no manifest refresh; "
                "for engine sources, skips git fsck (pins are still checked)."
            ),
        ),
    ] = False,
    staging: Annotated[
        bool,
        typer.Option(
            "--staging",
            help="Report abandoned .staging/ downloads only — no audit, no hashing.",
        ),
    ] = False,
    json_output: JsonOption = False,
) -> None:
    """Audit the archive against its records (complete vs valid)."""

    def body() -> ReadResult:
        scoped = repo if repo is not None else model
        mode = "staging" if staging else "quick" if quick else "full"
        out = JsonOutput(path, mode, scoped) if json_output else TextOutput(path, quick)
        resolve_repo_alias(repo, model, out.alias_note)
        if staging:
            return _staging_scan(path, scoped, out)
        return _Audit(path, scoped, quick, out).run()

    run_read(SCHEMA, json_output, body)


def _finish(out: TextOutput | JsonOutput, exit_code: int) -> ReadResult:
    """The run's result; in text mode everything but the exit code is already printed."""
    if isinstance(out, TextOutput):
        return ReadResult(exit_code=exit_code)
    return ReadResult(out.message, out.data(finished=True), exit_code, out.next_steps)


def _interrupted(out: TextOutput | JsonOutput, exc: KeyboardInterrupt, what: str) -> ReadStop:
    """The stop for Ctrl-C (or a signal) during ``what``, keeping what was checked."""
    out.end_progress()
    said, code = interruption(exc)
    return ReadStop(
        f"{said} — {what} incomplete",
        exit_code=code,
        prefix="",
        data=out.data(finished=False) if isinstance(out, JsonOutput) else None,
        next_steps=out.next_steps if isinstance(out, JsonOutput) else None,
    )


def _staging_scan(path: Path, model: str | None, out: TextOutput | JsonOutput) -> ReadResult:
    """Report abandoned ``.staging/`` downloads only — no audit, no hashing.

    The ``--staging`` short-circuit: it never walks ``models/``, hashes
    nothing, and writes nothing (not even the manifest sidecar a full
    verify refreshes). A leftover is informational, so a clean scan and
    a scan that finds leftovers both exit 0.
    """
    try:
        require_readable_archive(path)
        leftovers = staging_leftovers(path)
    except (ArchiveError, OSError) as exc:
        # An unreadable .staging/ (foreign-uid copy, NAS fault) is a
        # clean exit-1, never a traceback — same contract as a bad path.
        raise ReadStop(str(exc)) from exc
    except KeyboardInterrupt as exc:
        raise _interrupted(out, exc, "scan") from None
    if model is not None:
        check_model_id(model)  # malformed shape → exit 1, before any listing
        scoped = [left for left in leftovers if left.model_id == model]
        if not scoped:
            raise unknown_staging_model(path, model, [left.model_id for left in leftovers])
        leftovers = scoped
    out.staging(leftovers)
    return _finish(out, 0)


class _Audit:
    """One audit: the models, then each archive-wide section, then the exit code."""

    def __init__(
        self, path: Path, model: str | None, quick: bool, out: TextOutput | JsonOutput
    ) -> None:
        self._path = path
        self._model = model
        self._quick = quick
        self._out = out
        self._running = "audit"

    def run(self) -> ReadResult:
        """Run every step; what ends it early keeps the results so far."""
        try:
            return _finish(self._out, self._steps())
        except KeyboardInterrupt as exc:
            raise _interrupted(self._out, exc, self._running) from None
        except OSError as exc:
            if isinstance(self._out, TextOutput):
                raise  # every finished result is already on the screen
            raise ReadStop(
                f"cannot read the archive: {exc}",
                data=self._out.data(finished=False),
                next_steps=self._out.next_steps,
            ) from exc

    def _steps(self) -> int:
        path, model, quick, out = self._path, self._model, self._quick, self._out
        scope = produced_scope(model)
        if model is not None and scope is None:
            check_model_id(model)
        out.begin(index_pairings(path))
        try:
            report = verify_archive(
                path, model=model, quick=quick, on_result=out.model, events=out.events
            )
        except ArchiveError as exc:
            raise ReadStop(str(exc)) from exc
        with_produced = has_produced(path, model, scope)
        if model is not None and not report.models and not with_produced:
            raise unknown_model(path, model)
        # Engine sources are archive-wide: a --repo audit skips them (spec
        # 0031 criterion 8), and an archive without sources/ prints as before.
        with_sources = model is None and has_sources(path)
        with_pairings = has_pairings(path)
        held = [
            name
            for name, present in (
                ("engine sources", with_sources),
                ("pairings", with_pairings),
                ("produced versions", with_produced),
            )
            if present
        ]
        # An archive holding only pairings (spec 0034 criterion 6) or only
        # produced versions (spec 0036) is not empty.
        if not report.models and not held:
            out.models_done(report, "archive is empty (no models)", None)
            out.leftovers(self._leftovers())
            return 0
        out.models_done(
            report,
            _headline(report, held) if scope is None else None,
            _NOT_REWRITTEN if report.manifests_not_rewritten else None,
        )
        exits = []
        if with_produced:
            self._running = "produced-version checks"
            produced = check_produced(path, scope, quick, out.events, out.version)
            out.produced(produced)
            exits.append(produced.exit_code)
        if with_sources:
            self._running = "source checks"
            sources = check_sources(path, quick, out.source)
            out.sources(sources)
            exits.append(sources.exit_code)
        if with_pairings:
            # Pairings are checked under --quick and --repo too (spec 0033
            # criterion 10): none of their checks hashes payload bytes.
            self._running = "pairing checks"
            pairings = check_pairings(path, model, out.pairing)
            out.pairings(pairings)
            exits.append(pairings.exit_code)
        # The footer is informational and prints before the drift exit — a
        # forgotten download must surface even when the audit itself fails.
        out.leftovers(self._leftovers())
        return _exit_code(report, exits)

    def _leftovers(self) -> list[StagingLeftover] | None:
        """Abandoned downloads in scope, or None when ``.staging/`` cannot be read.

        Best-effort: a symlinked or unreadable ``.staging/`` is surfaced by
        ``--staging`` (exit 1), never by crashing a successful audit.
        """
        try:
            found = staging_leftovers(self._path)
        except (ArchiveError, OSError):
            return None
        return [left for left in found if self._model is None or left.model_id == self._model]


def _exit_code(report: VerifyReport, section_exits: list[int]) -> int:
    """Drift anywhere wins; then the first section's own code; then the layout."""
    if report.drifted or 5 in section_exits:
        return 5
    if any(section_exits):
        return next(code for code in section_exits if code)
    # Exit 1, not 5: nothing is damaged, but a scheduled verify must
    # go red until the layout is converted (spec 0017 criterion 3).
    return 1 if report.unmigrated else 0


def _headline(report: VerifyReport, held: list[str]) -> str:
    """The summary line, or what an archive with no models still holds."""
    if report.models:
        return _summary_line(report)
    if len(held) == 1:
        return f"no models ({held[0]} only)"
    return f"no models ({', '.join(held[:-1])} and {held[-1]})"
