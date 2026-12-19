"""``verify --json``: the run's results collected into one document (spec 0041 criterion 12).

Results are kept as they arrive, so an interrupted run still reports what
it had checked. Progress and warnings go to stderr as JSON lines. The key
names are published (ADR 0005): see the spec's "JSON fields" section and
``docs/json-output.md``. The values are built in
:mod:`llm_preserver.cli.verify_cmd.json_items`.
"""

from pathlib import Path

from llm_preserver.cli.json_values import archive_path
from llm_preserver.cli.read_result import echo_event
from llm_preserver.cli.verify_cmd import json_items
from llm_preserver.cli.verify_cmd.pairings import pairings_summary
from llm_preserver.cli.verify_cmd.produced import produced_summary
from llm_preserver.cli.verify_cmd.render import QUICK_NOTE
from llm_preserver.cli.verify_cmd.section import Section
from llm_preserver.cli.verify_cmd.sources import QUICK_SOURCES_NOTE, pin_command, sources_summary
from llm_preserver.envelope import NextCommand
from llm_preserver.model_scan import StagingLeftover
from llm_preserver.pairings.index import PairingIndex
from llm_preserver.verify import ModelVerifyResult, ProgressEvents, VerifyReport
from llm_preserver.verify.pairings import PairingCheck, PairingsReport
from llm_preserver.verify.produced import ProducedReport, VersionCheck
from llm_preserver.verify.sources import SourceCheck, SourcesReport

SCHEMA = "llm-preserver.verify/1"

Items = list[dict[str, object]]


class JsonOutput:
    """Collects; :class:`~llm_preserver.cli.verify_cmd.text_output.TextOutput` prints.

    Attributes:
        events: Progress hooks writing ``model-start`` and ``file-start``.
        next_steps: The recovery commands the findings call for.
    """

    def __init__(self, path: Path, mode: str, repo: str | None) -> None:
        self._root = path.absolute()
        self._mode = mode
        self._quick = mode == "quick"
        self._repo = repo
        self._index: PairingIndex | None = None
        self._said: list[str] = []
        self._notes: list[str] = []
        self._not_rewritten = False
        self._models: Items | None = None
        self._produced: dict[str, object] | None = None
        self._sources: dict[str, object] | None = None
        self._pairings: dict[str, object] | None = None
        self._abandoned: Items | None = None
        self._versions_seen: Items = []
        self._sources_seen: Items = []
        self._pairings_seen: Items = []
        self.next_steps: list[NextCommand] = []
        self.events = ProgressEvents(
            on_model_start=lambda model_id, count, size: echo_event(
                "model-start", model_id=model_id, file_count=count, recorded_bytes=size
            ),
            on_file_start=lambda rel, size: echo_event("file-start", path=rel, size_bytes=size),
        )

    @property
    def message(self) -> str:
        """Every summary line the text report prints, on one line."""
        return "; ".join(self._said)

    def data(self, *, finished: bool) -> dict[str, object]:
        """The envelope's ``data``.

        Args:
            finished: False when the run was interrupted or hit a disk
                error; a section it was in holds only what had been checked.
        """
        return {
            "archive": archive_path(self._root),
            "mode": self._mode,
            "repo": self._repo,
            "finished": finished,
            "manifests_not_rewritten": self._not_rewritten,
            "models": self._models,
            "produced": self._produced,
            "engine_sources": self._sources,
            "pairings": self._pairings,
            "abandoned_downloads": self._abandoned,
            "notes": self._notes,
        }

    def alias_note(self, note: str) -> None:
        """The ``--model`` deprecation note."""
        echo_event("note", message=note)

    def begin(self, index: PairingIndex | None) -> None:
        """Models are about to be checked (a produced ``--repo`` has none).

        Args:
            index: The archive's pairings, or None when they could not be read.
        """
        self._index = index
        if self._repo is None or not self._repo.startswith("@"):
            self._models = []
        if self._quick:
            self._notes.append(QUICK_NOTE)

    def end_progress(self) -> None:
        """Nothing: every event is a whole line."""

    def model(self, result: ModelVerifyResult) -> None:
        """One model, as its audit completes."""
        if self._models is not None:
            self._models.append(json_items.model_item(self._root, result, self._index))
        if result.manifest_error is not None:
            echo_event(
                "manifest-not-refreshed", model_id=result.model_id, error=result.manifest_error
            )

    def models_done(self, report: VerifyReport, headline: str | None, note: str | None) -> None:
        """The models' summary line and the manifests note."""
        self._not_rewritten = report.manifests_not_rewritten
        if headline is not None:
            self._said.append(headline)
        if note is not None:
            self._notes.append(note)
        if report.unmigrated:
            self._next(
                ["llm-preserver", "migrate", str(self._root), "--plan"],
                "show how migrate would give every repo its own directory",
            )

    def version(self, check: VersionCheck) -> None:
        """One produced version, as its check completes."""
        self._versions_seen.append(json_items.version_item(check, self._quick, self._index))
        self._produced = json_items.partial("versions", self._versions_seen, "strays os_metadata")

    def produced(self, section: Section[ProducedReport]) -> None:
        """The produced-versions section."""
        self._produced = json_items.produced_section(self._root, section, self._quick, self._index)
        report = section.report
        if report is None:
            self._said.append(f"produced versions not checked: {section.error}")
        elif report.versions or report.strays or report.metadata:
            self._said.append(produced_summary(report))
        elif self._models is None:
            self._said.append("no produced versions")

    def source(self, check: SourceCheck) -> None:
        """One engine source, as its check completes."""
        self._sources_seen.append(json_items.source_item(check, self._quick))
        self._sources = json_items.partial("sources", self._sources_seen, "undeclared")
        for sha in check.unrecorded_pins:
            self._next(
                pin_command(check, sha, self._root),
                "record a pin ref that sources.json lacks (an interrupted pin?)",
            )

    def sources(self, section: Section[SourcesReport]) -> None:
        """The whole engine-sources section."""
        self._sources = json_items.sources_section(section, self._quick)
        if section.report is None:
            self._said.append(f"sources not checked: {section.error}")
        else:
            self._said.append(sources_summary(section.report))
            if self._quick:
                self._notes.append(QUICK_SOURCES_NOTE)

    def pairing(self, check: PairingCheck) -> None:
        """One pairing, as its check completes."""
        self._pairings_seen.append(json_items.pairing_item(check))
        self._pairings = json_items.partial("pairings", self._pairings_seen, "")

    def pairings(self, section: Section[PairingsReport]) -> None:
        """The whole pairings section."""
        self._pairings = json_items.pairings_section(section)
        if section.report is None:
            self._said.append(f"pairings not checked: {section.error}")
        elif section.report.pairings:
            self._said.append(pairings_summary(section.report))

    def leftovers(self, found: list[StagingLeftover] | None) -> None:
        """The abandoned downloads a normal run notices; None when they cannot be read."""
        if found is None:
            return
        self._abandoned = [json_items.staging_item(left) for left in found]
        if found:
            self._next(
                ["llm-preserver", "verify", str(self._root), "--staging"],
                "list the abandoned downloads in .staging/",
            )

    def staging(self, found: list[StagingLeftover]) -> None:
        """The whole ``--staging`` report."""
        self._abandoned = [json_items.staging_item(left) for left in found]
        count = f"{len(found)} abandoned download(s)" if found else "no abandoned downloads"
        self._said.append(f"{count} in .staging/")

    def _next(self, argv: list[str], why: str) -> None:
        self.next_steps.append(NextCommand(argv, why))
