"""``admit @NAMESPACE/NAME --output LOCAL:ARCHIVED --input PATH --tool URL@SHA`` (spec 0036).

A leftover staging directory from a killed run is named on stderr in
both modes (and listed in the envelope's ``data.leftover_staging``);
it never changes the exit code and is never deleted. So is an input
model with no license file to copy (``data.models_without_license_files``)
and a license file whose record holds no SHA-256 (spec 0038). Each output's copy
and hash is one progress event on stderr (a JSON line under ``--json``).
An interrupt says whether the version had already appeared: once the
rename has happened the version is admitted, whatever came after.

Criterion 1: the flags map one to one onto
:class:`~llm_preserver.produced.request.AdmitRequest`. The rendering
plumbing (one ADR 0005 envelope under ``--json``, the same exit code
either way, no prompts) and the ``file://`` test seam
(``cli.sources_cmd.URL_POLICY``) are the ``sources`` group's, reused.
"""

from pathlib import Path
from typing import Annotated

import typer

from llm_preserver.cli.app import ArchivePath, app
from llm_preserver.cli.sources_cmd.add import JsonOption, PlanOption
from llm_preserver.cli.sources_cmd.output import Outcome, current_policy, event_sink, run_command
from llm_preserver.produced.admit import AdmitRequest, AdmitResult, admit
from llm_preserver.produced.checks import AdmitRefusedError
from llm_preserver.produced.ids import ProducedId, existing_versions
from llm_preserver.produced.recipe import stored_aux_rel
from llm_preserver.render import clean_text

SCHEMA = "llm-preserver.admit/1"

OutputOption = Annotated[
    list[str] | None,
    typer.Option(
        "--output",
        help="LOCAL:ARCHIVED: a file your tool wrote, and its path inside the version "
        "(<format>/<file>, format gguf, hf-snapshot or mlx). Split at the last ':'. "
        "Repeatable; at least one.",
    ),
]
InputOption = Annotated[
    list[str] | None,
    typer.Option(
        "--input",
        help="OWNER/REPO/PATH of an archived model file the outputs were made from, or "
        "@NAMESPACE/NAME/v<N>/PATH of an admitted version's file. Repeatable; at least one.",
    ),
]
ConfigOption = Annotated[
    list[Path] | None,
    typer.Option(
        "--config",
        help="A config file the command read (UTF-8, at most 1 MiB); stored in the "
        "version's recipe/configs/ under its base name. Repeatable.",
    ),
]
AuxOption = Annotated[
    list[Path] | None,
    typer.Option(
        "--aux",
        help="An auxiliary input (imatrix, calibration set, training data); hashed and "
        "recorded, not stored. Repeatable.",
    ),
]
StoreAuxOption = Annotated[
    list[Path] | None,
    typer.Option(
        "--store-aux",
        help="An auxiliary input to keep: hashed, recorded, and a copy stored in the "
        "version under recipe/auxiliary/ by its base name. Repeatable.",
    ),
]
ReproducibleOption = Annotated[
    str,
    typer.Option(
        "--reproducible",
        help="deterministic, nondeterministic or unknown; recorded, never checked.",
    ),
]

INTERRUPTED = "the staging directory was removed and nothing was admitted"


@app.command("admit")
def admit_command(
    produced_id: Annotated[
        str, typer.Argument(help="The produced id, @NAMESPACE/NAME.", metavar="@NAMESPACE/NAME")
    ],
    path: ArchivePath,
    tool: Annotated[
        str, typer.Option("--tool", help="URL@SHA: the tool's declared source, full commit.")
    ],
    outputs: OutputOption = None,
    inputs: InputOption = None,
    command: Annotated[
        str | None, typer.Option("--command", help="The command that made the outputs, verbatim.")
    ] = None,
    command_file: Annotated[
        Path | None,
        typer.Option(
            "--command-file",
            help="Read the command from FILE (verbatim, one trailing newline dropped).",
        ),
    ] = None,
    note: Annotated[str | None, typer.Option("--note", help="Free text stored verbatim.")] = None,
    configs: ConfigOption = None,
    aux: AuxOption = None,
    store_aux: StoreAuxOption = None,
    reproducible: ReproducibleOption = "unknown",
    plan: PlanOption = False,
    json_output: JsonOption = False,
) -> None:
    """Admit a model you made as a new version of @NAMESPACE/NAME, with its recipe.

    Every input is checked first (the archived inputs as recorded, the
    tool commit declared and fetched, the outputs regular files under a
    known format directory) and every problem is listed in one run;
    nothing is written on a refusal. The outputs are then copied into
    the archive, hashed from the copy, locked, and recorded under
    models/@NAMESPACE/NAME/v<N>/ beside recipe/recipe.json. The tool
    never runs your quantizer or trainer; a version is never changed.
    """
    request = AdmitRequest(
        produced_id=produced_id,
        outputs=list(outputs or []),
        inputs=list(inputs or []),
        tool=tool,
        command=command,
        command_file=command_file,
        note=note,
        configs=list(configs or []),
        aux=list(aux or []),
        store_aux=list(store_aux or []),
        reproducible=reproducible,
    )

    before = _versions(path, produced_id)

    def interrupted() -> str:
        appeared = sorted(set(_versions(path, produced_id)) - set(before))
        if not appeared:
            return INTERRUPTED
        return (
            f"the admission was stopped after {produced_id} v{appeared[-1]} was admitted; "
            f"run verify --repo {produced_id} to check it"
        )

    def body() -> Outcome:
        try:
            result = admit(
                path,
                request,
                plan=plan,
                policy=current_policy(),
                on_event=event_sink(json_output),
            )
        except AdmitRefusedError as exc:
            return Outcome(
                message=f"refusing the admission: {len(exc.problems)} problem(s)",
                data={"problems": [problem.to_dict() for problem in exc.problems]},
                lines=[f"  {problem.input}: {problem.detail}" for problem in exc.problems],
                exit_code=exc.exit_code,
                next_steps=exc.next_steps,
            )
        for line in _notes(result):
            typer.echo(clean_text(line, single_line=True), err=True)
        return Outcome(
            message=_message(result),
            data=result.to_dict(),
            lines=_lines(result),
            exit_code=result.exit_code,
            next_steps=result.next_steps,
        )

    run_command(SCHEMA, json_output, body, interrupted=interrupted)


def _versions(root: Path, text: str) -> list[int]:
    """The versions ``text`` has now; none when it is not a valid id or cannot be read."""
    try:
        return existing_versions(root.absolute(), ProducedId.parse(text))
    except (ValueError, OSError):
        return []


def _notes(result: AdmitResult) -> list[str]:
    """The stderr ``note:`` lines, printed in both modes; none changes the exit code."""
    notes = [
        f"note: {leftover} is left from a killed admit; it is never deleted "
        "automatically (inspect it, then remove it by hand)"
        for leftover in result.leftover_staging
    ]
    notes += [
        f"note: input {model} has no license file to copy; the recipe carries its "
        "license as its record states it"
        for model in result.models_without_license_files
    ]
    recorded = "would be recorded" if result.plan else "is recorded"
    notes += [
        f"note: {item.model_id}/{item.source_path}: its record holds no SHA-256, so it "
        f"could not be checked against its record; its copy's own hash {recorded}"
        for item in result.unhashed_license_files
    ]
    return notes


def _message(result: AdmitResult) -> str:
    where = f"{result.id} v{result.version}"
    if result.plan:
        return f"plan: would admit {where} at {result.path}; nothing was written"
    if result.already_admitted:
        return (
            f"{where} already holds this recipe and these outputs; nothing was written "
            f"({result.path})"
        )
    if result.damaged_note is not None:
        return f"admitted {where} at {result.path}; {result.damaged_note}"
    return f"admitted {where} at {result.path}"


def _lines(result: AdmitResult) -> list[str]:
    lines = [f"  recipe sha256: {result.recipe_sha256}"]
    if result.matches_recipe_of is not None:
        lines.append(
            f"  v{result.matches_recipe_of} has the same recipe; the real run compares "
            "output hashes and reports it if they match too"
        )
    if not result.complete:
        lines.append("  the tool commit's submodule closure is incomplete (see next)")
    lines += [f"  {output.path}  {output.size} bytes" for output in result.outputs]
    verb = "would store" if result.plan else "stored"
    lines += [
        f"  {verb} aux {aux.name} as {stored_aux_rel(aux.name)}  {aux.size} bytes"
        for aux in result.stored_aux
    ]
    verb = "would copy" if result.plan else "copied"
    lines += [
        f"  {verb} license {item.model_id}/{item.source_path} as {item.stored_as}"
        + (f"  via {item.via}" if item.via else "")
        for item in result.license_files
    ]
    return lines
