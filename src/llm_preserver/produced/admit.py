"""``admit``: check a recipe, then archive a produced version (spec 0036).

Order of work: the archive gates (exit 1); every check on the request,
collected so one refusal lists everything, each naming its flag
(:mod:`.checks`, :mod:`.recipe_checks`, :mod:`.input_checks`), and the
secret scan of the command, the note and every config; the input
models' license files found and checked (:mod:`.license_copies`, spec
0038), so ``--plan`` refuses on a damaged one too; the auxiliary
inputs hashed once everything else passed (``--store-aux`` ones are
also copied into ``recipe/auxiliary/``, spec 0038); the recipe built from what
passed; ``sources pin`` for the tool commit, exactly as ``pair add``
pins its engine; then, unless ``--plan``, the version assembled in
staging and renamed into ``models/@NAMESPACE/NAME/v<N>/``
(:mod:`.stage`), or the existing identical version reported. A pin
whose closure is partial still admits the version, and the run exits
with ``sources pin``'s partial code (4 for a failed fetch).

The tool never produces anything (ADR 0006 rule 8): the owner's
quantizer or trainer has already run, and ``admit`` starts when the
outputs exist. It records what was declared, after checking that every
named input is archived as recorded.
"""

import os
from collections.abc import Callable
from pathlib import Path

from llm_preserver.pairings.checks import check_secrets
from llm_preserver.pairings.inputs import RecordBook
from llm_preserver.pairings.problems import Findings, Problem
from llm_preserver.references import Reference
from llm_preserver.sources.add import require_write_gate
from llm_preserver.sources.models import SOURCES_SCHEMA_VERSION
from llm_preserver.sources.pin import pin_source
from llm_preserver.sources.store import load_sources
from llm_preserver.sources.urls import UrlPolicy

from .checked_input import input_licenses
from .checks import AdmitRefusedError, check_id, check_outputs, check_tool, read_command
from .existing import leftover_staging, versions_with_identity
from .ids import version_dir
from .input_checks import check_inputs
from .license_copies import collect_license_copies
from .marker import as_source_error, require_produced_layout
from .recipe import (
    MAX_RECIPE_BYTES,
    RECIPE_SCHEMA_VERSION,
    Recipe,
    canonical_bytes,
    identity_sha256,
    recipe_sha256,
)
from .recipe_checks import (
    check_aux,
    check_configs,
    check_reproducible,
    hash_aux,
)
from .request import AdmitRequest, AdmitResult, AdmittedOutput
from .stage import next_version, stage_version
from .stage_files import RecipeMaterial

__all__ = ["AdmitRequest", "AdmitResult", "admit"]

EventSink = Callable[[str, dict[str, object]], None]

SCAN_HIT_REMEDY = (
    "remove it and run again (there is no override, and an admitted version can never be edited)"
)
"""What a secret-scan hit in the command, the note or a config tells the human."""


def admit(
    root: Path,
    request: AdmitRequest,
    *,
    plan: bool = False,
    policy: UrlPolicy | None = None,
    on_event: EventSink | None = None,
) -> AdmitResult:
    """Check ``request`` and archive its outputs as a new produced version.

    Args:
        root: The archive root.
        request: What to admit.
        plan: Run every check and report the version it would write;
            copy, pin, hash outputs and write nothing.
        policy: Accepted URL schemes; HTTPS-only when None.
        on_event: Receives ``sources pin``'s fetch events and one
            ``output-copy`` and one ``output-hash`` event per output, per
            stored aux input and per license copy.

    Returns:
        The admitted, already admitted, or planned version.

    Raises:
        AdmitRefusedError: The request has problems (exit 2, or 5 for
            an archived input or license file that no longer matches its
            record or recipe, or a stored aux input or license file that
            changed during the admission).
        SourceError: A fault of the archive (exit 1, including an input
            version too new to read) or the environment (exit 3),
            including another ``admit`` of the same id.
    """
    root = root.absolute()
    require_write_gate(root)
    as_source_error(root, require_produced_layout)
    findings = Findings()
    produced_id = check_id(root, request.produced_id, findings)
    outputs = check_outputs(request.outputs, findings)
    book = RecordBook(root)
    inputs = check_inputs(request.inputs, book, findings)
    tool = check_tool(root, request.tool, load_sources(root), policy, findings)
    command, scanned = read_command(request.command, request.command_file, findings)
    configs = check_configs(request.configs, findings)
    pending_aux = check_aux(request.aux, request.store_aux, findings)
    reproducible = check_reproducible(request.reproducible, findings)
    scanned = [*scanned, ("--note", request.note), *[(c.label, c.text) for c in configs]]
    check_secrets(scanned, findings, remedy=SCAN_HIT_REMEDY)
    copies = collect_license_copies(inputs, book, findings)
    aux, stored = hash_aux(pending_aux, findings) if not findings.problems else ([], [])
    if (
        findings.problems
        or produced_id is None
        or tool is None
        or command is None
        or reproducible is None
    ):
        raise AdmitRefusedError(findings.problems, next_steps=findings.next_steps)
    recipe = Recipe(
        schema_version=RECIPE_SCHEMA_VERSION,
        inputs=[found.recipe_input() for found in inputs],
        tool=Reference(
            kind="commit",
            target=tool.url,
            pin=tool.sha,
            target_schema_version=SOURCES_SCHEMA_VERSION,
        ),
        command=command,
        configs=[config.recipe_config() for config in configs],
        aux=aux,
        reproducible=reproducible,
        note=request.note,
        licenses=input_licenses(inputs),
        license_files=copies.entries,
    )
    size = len(canonical_bytes(recipe))
    if size > MAX_RECIPE_BYTES:
        raise AdmitRefusedError([_too_large(size)], next_steps=findings.next_steps)
    digest = recipe_sha256(recipe)
    stored_aux = [item for item in aux if item.stored]
    identity = identity_sha256(recipe)
    leftovers = leftover_staging(root, produced_id, os.getpid())
    pins = [pin_source(root, tool.url, tool.sha, policy=policy, plan=plan, on_event=on_event)]
    if plan:
        number = next_version(root, produced_id)
        matches = versions_with_identity(root, produced_id, identity)
        return AdmitResult(
            id=str(produced_id),
            version=number,
            path=str(version_dir(root, produced_id, number)),
            recipe_sha256=digest,
            plan=True,
            outputs=[AdmittedOutput(path=output.path, size=output.size) for output in outputs],
            matches_recipe_of=matches[0].number if matches else None,
            pins=pins,
            leftover_staging=leftovers,
            stored_aux=stored_aux,
            license_files=copies.entries,
            archive=root,
            models_without_license_files=copies.without,
            unhashed_license_files=copies.unhashed,
        )
    material = RecipeMaterial(configs=configs, stored_aux=stored, license_copies=copies.sources)
    staged = stage_version(
        root, produced_id, outputs, recipe, (digest, identity), material, on_event
    )
    return AdmitResult(
        id=str(produced_id),
        version=staged.number,
        path=str(staged.path),
        recipe_sha256=digest,
        plan=False,
        outputs=staged.outputs,
        already_admitted=staged.already_admitted,
        damaged_matches=staged.damaged,
        pins=pins,
        leftover_staging=leftovers,
        stored_aux=[] if staged.already_admitted else stored_aux,
        license_files=[] if staged.already_admitted else copies.entries,
        archive=root,
        models_without_license_files=copies.without,
        unhashed_license_files=[] if staged.already_admitted else copies.unhashed,
    )


def _too_large(size: int) -> Problem:
    """The refusal for a recipe no reader would read (criterion 6)."""
    return Problem(
        2,
        "--command / --note",
        f"the recipe would be {size} bytes once written (JSON escapes non-ASCII and control "
        f"characters), above the {MAX_RECIPE_BYTES} bytes every reader reads; shorten the "
        "command or the note",
    )
