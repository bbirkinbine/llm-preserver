"""``verify``'s human report, printed as each result arrives."""

import sys
from pathlib import Path

import typer

from llm_preserver.cli.verify_cmd.pairings import print_pairings
from llm_preserver.cli.verify_cmd.produced import print_produced
from llm_preserver.cli.verify_cmd.progress import ProgressRenderer
from llm_preserver.cli.verify_cmd.render import QUICK_NOTE, _echo_result, _staging_line
from llm_preserver.cli.verify_cmd.section import Section
from llm_preserver.cli.verify_cmd.sources import echo_repo, print_sources
from llm_preserver.model_scan import StagingLeftover
from llm_preserver.pairings.index import PairingIndex
from llm_preserver.render import clean_text
from llm_preserver.verify import ModelVerifyResult, ProgressEvents, VerifyReport
from llm_preserver.verify.pairings import PairingCheck, PairingsReport
from llm_preserver.verify.produced import ProducedReport, VersionCheck
from llm_preserver.verify.sources import SourceCheck, SourcesReport


class TextOutput:
    """Prints; :class:`~llm_preserver.cli.verify_cmd.json_output.JsonOutput` collects.

    The two share their method names, so the command runs the same steps
    for both. Each method is called with a result as soon as it exists.
    """

    def __init__(self, path: Path, quick: bool) -> None:
        self._path = path
        self._quick = quick
        self._index: PairingIndex | None = None
        self._renderer = ProgressRenderer(sys.stderr)
        self.events = ProgressEvents(
            on_model_start=self._renderer.on_model_start,
            on_file_start=self._renderer.on_file_start,
            on_file_bytes=self._renderer.on_file_bytes,
        )

    def alias_note(self, note: str) -> None:
        """The ``--model`` deprecation note."""
        typer.echo(note, err=True)

    def begin(self, index: PairingIndex | None) -> None:
        """Say that a quick run skips hashing, before anything is checked.

        Args:
            index: The archive's pairings, or None when they could not be read.
        """
        self._index = index
        if self._quick:
            typer.echo(QUICK_NOTE)

    def end_progress(self) -> None:
        """Finish the live-progress line."""
        self._renderer.finish_line()

    def model(self, result: ModelVerifyResult) -> None:
        """One model, as its audit completes."""
        self.end_progress()
        _echo_result(result, self._index)

    def models_done(self, report: VerifyReport, headline: str | None, note: str | None) -> None:
        """The models' summary line and the manifests note."""
        for line in (headline, note):
            if line is not None:
                typer.echo(line)

    def version(self, check: VersionCheck) -> None:
        """Nothing: produced versions print together, after their summary."""

    def produced(self, section: Section[ProducedReport]) -> None:
        """The produced-versions section."""
        self.end_progress()
        print_produced(section, self._index)

    def source(self, check: SourceCheck) -> None:
        """One engine source, as its check completes."""
        echo_repo(check, self._path)

    def sources(self, section: Section[SourcesReport]) -> None:
        """The rest of the engine-sources section."""
        print_sources(section)

    def pairing(self, check: PairingCheck) -> None:
        """Nothing: pairings print together, after their summary."""

    def pairings(self, section: Section[PairingsReport]) -> None:
        """The pairings section."""
        print_pairings(section)

    def leftovers(self, found: list[StagingLeftover] | None) -> None:
        """The informational abandoned-download note, if any.

        Printed on every plain-verify path (including ``--quick`` and an
        empty-``models/`` archive) so a routine audit never silently hides
        a forgotten download. It never changes the exit code.
        """
        if not found:
            return
        noun = "download" if len(found) == 1 else "downloads"
        typer.echo(f"note: {len(found)} abandoned {noun} in .staging/ — run 'verify --staging'")

    def staging(self, found: list[StagingLeftover]) -> None:
        """The whole ``--staging`` report."""
        if not found:
            typer.echo("no abandoned downloads in .staging/")
        for left in found:
            typer.echo(clean_text(_staging_line(left), single_line=True))
