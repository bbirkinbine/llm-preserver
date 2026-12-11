"""``pair add``: record which engine commit ran which model files (spec 0033).

Order of work: the archive gates; every check on the request, collected
so one refusal lists everything (:mod:`.checks`); a match against the
model's existing pairings (an identical re-run returns the existing one
and writes nothing new); then, unless ``--plan``, ``sources pin`` for
the engine and each dependency (spec 0031, with its submodule closure);
and last the pairing directory itself (:mod:`.store`). A pin whose
closure is partial still gets its pairing written, and the run exits
with ``sources pin``'s partial code (5, then 3, then 4).

The tool never chooses an engine, a commit or a launch line (ADR 0004
rule 11): it records what the human or agent declared, after checking
that every named thing is in the archive.
"""

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from llm_preserver.envelope import NextCommand, redact_userinfo
from llm_preserver.references import Reference
from llm_preserver.sources.add import require_layout, require_write_gate
from llm_preserver.sources.models import SOURCES_SCHEMA_VERSION, utc_now
from llm_preserver.sources.pin import PinResult, pin_source
from llm_preserver.sources.pin_records import partial_exit_code
from llm_preserver.sources.store import load_sources
from llm_preserver.sources.urls import UrlPolicy

from .checks import (
    CheckedCommit,
    Findings,
    PairingRefusedError,
    check_commits,
    check_files,
    read_launch,
)
from .inputs import RecordBook, ResolvedFile, split_depends_arg
from .models import (
    PAIRING_SCHEMA_VERSION,
    PairedFile,
    PairingFile,
    PairingReadError,
    load_pairing,
)
from .paths import base_name, model_pairings_dir, next_free_name, pairing_dirs, taken_names
from .store import write_pairing

EventSink = Callable[[str, dict[str, object]], None]

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class PairRequest:
    """A ``pair add`` request, as the human or agent declared it.

    Attributes:
        model_id: The primary file's model id; the pairing is filed under it.
        engine: The engine's declared source URL.
        commit: The engine commit, a full 40-hex SHA.
        files: ``PATH:ROLE`` arguments (``OWNER/REPO/PATH:ROLE`` for a companion).
        depends: ``URL@SHA`` arguments for dependency sources.
        launch: The launch line, verbatim.
        launch_file: A file holding the launch line instead.
        note: Free text, verbatim.
    """

    model_id: str
    engine: str
    commit: str
    files: list[str]
    depends: list[str] = field(default_factory=list)
    launch: str | None = None
    launch_file: Path | None = None
    note: str | None = None


@dataclass
class PairResult:
    """What ``add_pairing`` did; ``to_dict()`` is the envelope's ``data``.

    Attributes:
        id: The pairing directory's name.
        model_id: The model it is filed under.
        path: The pairing directory (absolute); for a plan, where it would go.
        already_recorded: An identical pairing existed; nothing new was written.
        plan: A ``--plan`` run, which wrote nothing.
        pairing: The pairing as recorded (or as it would be).
        pins: ``sources pin``'s result for the engine and each dependency.
        archive: The archive root, for the ``next`` commands.
    """

    id: str
    model_id: str
    path: str
    already_recorded: bool
    plan: bool
    pairing: PairingFile
    pins: list[PinResult]
    archive: Path

    @property
    def complete(self) -> bool:
        """True when every pin's submodule closure was followed."""
        return all(pin.complete for pin in self.pins)

    @property
    def exit_code(self) -> int:
        """0, or ``sources pin``'s partial code over every pin (never for a plan)."""
        if self.plan:
            return 0
        return partial_exit_code([link for pin in self.pins for link in pin.unfetchable])

    @property
    def next_steps(self) -> list[NextCommand]:
        """``sources pin`` for each pin whose closure is incomplete."""
        return [
            NextCommand(
                argv=["llm-preserver", "sources", "pin", pin.url, pin.sha, str(self.archive)],
                why="re-walk the submodule closure once its links can be fetched",
            )
            for pin in self.pins
            if not pin.complete and not self.plan
        ]

    def to_dict(self) -> dict[str, object]:
        """The envelope's ``data``."""
        return {
            "id": self.id,
            "model_id": self.model_id,
            "path": self.path,
            "already_recorded": self.already_recorded,
            "plan": self.plan,
            "complete": self.complete,
            "pairing": self.pairing.model_dump(mode="json"),
            "pins": [pin.to_dict() for pin in self.pins],
        }


def add_pairing(
    root: Path,
    request: PairRequest,
    *,
    plan: bool = False,
    policy: UrlPolicy | None = None,
    on_event: EventSink | None = None,
) -> PairResult:
    """Check ``request``, pin its commits, and record the pairing.

    Args:
        root: The archive root.
        request: What to record.
        plan: Run every check and report; write and fetch nothing.
        policy: Accepted URL schemes; HTTPS-only when None.
        on_event: Receives ``sources pin``'s fetch events.

    Returns:
        The recorded (or existing, or planned) pairing.

    Raises:
        PairingRefusedError: The request has problems (exit 2, or 5 for
            an archived file whose size disagrees with its record).
        SourceError: A fault of the archive or the environment, raised
            as ``sources pin`` raises it.
    """
    root = root.absolute()
    require_write_gate(root)
    require_layout(root)
    findings = Findings()
    launch = read_launch(request.launch, request.launch_file, findings)
    files = check_files(request.files, request.model_id, RecordBook(root), findings)
    commits = check_commits(
        root, _commit_slots(request, findings), load_sources(root), policy, findings
    )
    if findings.problems:
        raise PairingRefusedError(findings.problems, next_steps=findings.next_steps)
    engine, depends = commits[0], commits[1:]
    candidate = PairingFile(
        schema_version=PAIRING_SCHEMA_VERSION,
        id="",
        model_id=request.model_id,
        created_at=utc_now(),
        engine=_commit_ref(engine),
        depends=[_commit_ref(commit) for commit in depends],
        files=[_paired(found) for found in files],
        launch=launch,
        note=request.note,
    )
    home = model_pairings_dir(root, request.model_id)
    base = base_name(candidate.created_at.date(), engine.key.rsplit("/", 1)[-1])
    existing = find_identical(home, candidate)
    pins = [
        pin_source(root, commit.url, commit.sha, policy=policy, plan=plan, on_event=on_event)
        for commit in commits
    ]
    if existing is not None:
        directory, recorded = existing
    elif plan:
        directory = home / next_free_name(base, taken_names(home))
        recorded = candidate.model_copy(update={"id": directory.name})
    else:
        directory, recorded = write_pairing(
            root, home, base, lambda name: candidate.model_copy(update={"id": name})
        )
    return PairResult(
        id=directory.name,
        model_id=request.model_id,
        path=str(directory),
        already_recorded=existing is not None,
        plan=plan,
        pairing=recorded,
        pins=pins,
        archive=root,
    )


def find_identical(home: Path, candidate: PairingFile) -> tuple[Path, PairingFile] | None:
    """An existing pairing of the model whose content matches ``candidate``.

    A pairing this tool cannot read is skipped (``verify`` reports it).
    """
    wanted = candidate.content_key()
    for directory in pairing_dirs(home):
        try:
            existing = load_pairing(directory)
        except PairingReadError as exc:
            logger.warning("skipping an unreadable pairing while matching: %s", exc)
            continue
        if existing.content_key() == wanted:
            return directory, existing
    return None


def _commit_slots(request: PairRequest, findings: Findings) -> list[tuple[str, str, str]]:
    """``(input text, url, sha)`` for the engine, then each dependency.

    The input text shows ``URL @ SHA`` spaced, so the envelope's
    userinfo redaction (which reads ``scheme://...@`` as credentials)
    leaves it whole; any real userinfo in the URL is redacted here.
    """
    engine_url = redact_userinfo(request.engine)
    slots = [(f"--engine {engine_url} --commit {request.commit}", request.engine, request.commit)]
    for text in request.depends:
        try:
            url, sha = split_depends_arg(text)
        except ValueError as exc:
            findings.add(2, f"--depends {redact_userinfo(text)}", str(exc))
            continue
        slots.append((f"--depends {redact_userinfo(url)} @ {sha}", url, sha))
    return slots


def _commit_ref(commit: CheckedCommit) -> Reference:
    return Reference(
        kind="commit",
        target=commit.url,
        pin=commit.sha,
        target_schema_version=SOURCES_SCHEMA_VERSION,
    )


def _paired(found: ResolvedFile) -> PairedFile:
    sha256 = found.entry.sha256
    if sha256 is None:  # pragma: no cover - check_files refuses it first
        raise ValueError(f"{found.target} has no recorded SHA-256")
    return PairedFile(
        role=found.role,
        ref=Reference(
            kind="model-file",
            target=found.target,
            pin=sha256,
            target_schema_version=found.record_schema_version,
        ),
    )
