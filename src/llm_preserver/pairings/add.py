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
from pathlib import Path

from llm_preserver.envelope import redact_userinfo
from llm_preserver.references import Reference
from llm_preserver.sources.add import require_layout, require_write_gate
from llm_preserver.sources.models import SOURCES_SCHEMA_VERSION, utc_now
from llm_preserver.sources.pin import pin_source
from llm_preserver.sources.store import load_sources
from llm_preserver.sources.urls import UrlPolicy

from .checks import (
    CheckedCommit,
    Findings,
    PairingRefusedError,
    check_commits,
    check_files,
    check_secrets,
    read_launch,
)
from .inputs import RecordBook, ResolvedFile, split_depends_arg
from .models import (
    PAIRING_SCHEMA_VERSION,
    PairedFile,
    PairingFile,
    PairingReadError,
    load_pairing,
    written_schema_version,
)
from .partly_paired import ShardSetBook, partly_paired_sets
from .paths import base_name, model_pairings_dir, next_free_name, pairing_dirs, taken_names
from .request import PairRequest, PairResult
from .store import write_pairing

__all__ = ["PairRequest", "PairResult", "add_pairing", "find_identical"]

EventSink = Callable[[str, dict[str, object]], None]

SCAN_HIT_REMEDY = (
    "remove it and run again (there is no override, and a recorded pairing can never be edited)"
)
"""What a secret-scan hit in a launch line or note tells the human."""

logger = logging.getLogger(__name__)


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
            an archived file whose size disagrees with its record, or a
            produced version whose recipe no longer hashes to its pin).
        InputVersionNewerError: A produced version's record or recipe
            needs a newer reader (exit 1).
        SourceError: A fault of the archive or the environment, raised
            as ``sources pin`` raises it.
    """
    root = root.absolute()
    require_write_gate(root)
    require_layout(root)
    findings = Findings()
    launch, launch_texts = read_launch(request.launch, request.launch_file, findings)
    book = RecordBook(root)
    files = check_files(request.files, request.model_id, book, findings)
    commits = check_commits(
        root, _commit_slots(request, findings), load_sources(root), policy, findings
    )
    check_secrets([*launch_texts, ("--note", request.note)], findings, remedy=SCAN_HIT_REMEDY)
    if findings.problems:
        raise PairingRefusedError(findings.problems, next_steps=findings.next_steps)
    engine, depends = commits[0], commits[1:]
    paired = [_paired(found) for found in files]
    partly = partly_paired_sets([one.ref.target for one in paired], ShardSetBook(root, book))
    candidate = PairingFile(
        schema_version=written_schema_version(paired),
        id="",
        model_id=request.model_id,
        created_at=utc_now(),
        engine=_commit_ref(engine),
        depends=[_commit_ref(commit) for commit in depends],
        files=paired,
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
        partly_paired=partly,
    )


def find_identical(home: Path, candidate: PairingFile) -> tuple[Path, PairingFile] | None:
    """An existing pairing of the model whose content matches ``candidate``.

    A pairing this tool cannot read is skipped (``verify`` reports it),
    and so is one a newer tool wrote: it may differ in fields this tool
    does not know, so matching it could wrongly answer "already
    recorded" (spec 0034 review decision). A near-duplicate in its own
    dated directory loses nothing.
    """
    wanted = candidate.content_key()
    for directory in pairing_dirs(home):
        try:
            existing = load_pairing(directory)
        except PairingReadError as exc:
            logger.warning("skipping an unreadable pairing while matching: %s", exc)
            continue
        if existing.schema_version > PAIRING_SCHEMA_VERSION:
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
        version=found.version,
    )
