"""``pair add MODEL_ID --engine URL --commit SHA --file PATH:ROLE ... [ARCHIVE]`` (spec 0033).

Criteria 1-6a: the flags map one to one onto
:class:`~llm_preserver.pairings.request.PairRequest`. Spec 0037:
``MODEL_ID`` may be a produced ``@NAMESPACE/NAME``, whose files are
named ``v<N>/PATH``.
"""

from pathlib import Path
from typing import Annotated

import typer

from llm_preserver.cli.app import ArchivePath, JsonOption
from llm_preserver.cli.json_values import partly_paired_json
from llm_preserver.cli.pair_cmd import pair_app
from llm_preserver.cli.shard_text import partly_paired_lines
from llm_preserver.cli.sources_cmd.add import PlanOption
from llm_preserver.cli.sources_cmd.output import Outcome, current_policy, event_sink, run_command
from llm_preserver.pairings.add import PairRequest, PairResult, add_pairing
from llm_preserver.pairings.checks import PairingRefusedError

SCHEMA = "llm-preserver.pair.add/1"

FileOption = Annotated[
    list[str] | None,
    typer.Option(
        "--file",
        help="PATH:ROLE of an archived file of MODEL_ID (v<N>/PATH:ROLE for a produced "
        "@NAMESPACE/NAME); OWNER/REPO/PATH:ROLE or @NAMESPACE/NAME/v<N>/PATH:ROLE for "
        "another model's file. Roles: primary, projector, draft, adapter, encoder, vae, "
        "other; exactly one primary. Repeatable.",
    ),
]
DependsOption = Annotated[
    list[str] | None,
    typer.Option("--depends", help="URL@SHA of a declared, fetched dependency. Repeatable."),
]


@pair_app.command("add")
def add(
    model_id: Annotated[
        str,
        typer.Argument(
            help="The primary file's model id, OWNER/REPO, or an admitted @NAMESPACE/NAME."
        ),
    ],
    path: ArchivePath,
    engine: Annotated[str, typer.Option("--engine", help="The engine's declared source URL.")],
    commit: Annotated[str, typer.Option("--commit", help="Full 40-hex engine commit, fetched.")],
    files: FileOption = None,
    depends: DependsOption = None,
    launch: Annotated[
        str | None, typer.Option("--launch", help="The launch line, stored verbatim.")
    ] = None,
    launch_file: Annotated[
        Path | None,
        typer.Option(
            "--launch-file",
            help="Read the launch line from FILE (verbatim, one trailing newline dropped).",
        ),
    ] = None,
    note: Annotated[
        str | None,
        typer.Option("--note", help="Free text stored verbatim (GPUs, driver, CUDA, image)."),
    ] = None,
    plan: PlanOption = False,
    json_output: JsonOption = False,
) -> None:
    """Record a pairing: an engine commit, its dependencies, model files, launch line.

    Every input is checked first (files archived with matching sizes,
    commits declared and fetched, and no secret in the launch line or
    note) and every problem is listed in one run; nothing is written on
    a refusal. A secret is named by input and line, never echoed, and
    there is no override: edit the input. The engine and each
    dependency are then pinned with their submodule closure, as
    'sources pin' does. A pairing is never changed afterwards; an
    identical re-run returns the existing one. A file of a produced
    version is pinned by its SHA-256 and by its version's recipe
    SHA-256, and such a pairing is written as pairing.json schema 2.
    Naming only some shards of a sharded weight set is recorded with an
    advisory listing the others; say why with --note.
    """
    request = PairRequest(
        model_id=model_id,
        engine=engine,
        commit=commit,
        files=list(files or []),
        depends=list(depends or []),
        launch=launch,
        launch_file=launch_file,
        note=note,
    )

    def body() -> Outcome:
        try:
            result = add_pairing(
                path,
                request,
                plan=plan,
                policy=current_policy(),
                on_event=event_sink(json_output),
            )
        except PairingRefusedError as exc:
            return Outcome(
                message=f"refusing the pairing: {len(exc.problems)} problem(s)",
                data={"problems": [problem.to_dict() for problem in exc.problems]},
                lines=[f"  {problem.input}: {problem.detail}" for problem in exc.problems],
                exit_code=exc.exit_code,
                next_steps=exc.next_steps,
            )
        advisories = _advisories(result)
        return Outcome(
            message=_message(result),
            data={
                **result.to_dict(),
                "partly_paired_sets": partly_paired_json(result.partly_paired.sets),
                "advisories": advisories,
            },
            lines=[*_lines(result), *(f"  {line}" for line in advisories)],
            exit_code=result.exit_code,
            next_steps=result.next_steps,
        )

    run_command(SCHEMA, json_output, body)


def _message(result: PairResult) -> str:
    where = f"pairing {result.id} for {result.model_id}"
    if result.already_recorded:
        summary = f"{where} is already recorded at {result.path}"
        summary = f"plan: {summary}" if result.plan else summary
    elif result.plan:
        summary = f"plan: would record {where} at {result.path}"
    else:
        summary = f"recorded {where} at {result.path}"
    if not result.complete:
        could = "would not be" if result.plan else "could not be"
        missing = sum(len(pin.unfetchable) for pin in result.pins)
        summary += f"; pin closure incomplete: {missing} submodule commit(s) {could} fetched"
    return summary


def _advisories(result: PairResult) -> list[str]:
    """What the pairing leaves out of its shard sets, and a request for the reason."""
    lines = partly_paired_lines(result.partly_paired.sets)
    if lines and not (result.pairing.note or "").strip():
        if result.plan and not result.already_recorded:
            lines.append(
                "advisory: no note says why; a pairing cannot be changed once recorded, "
                "so give the reason now with --note"
            )
        else:
            lines.append(
                "advisory: no note says why, and a recorded pairing cannot be changed; "
                "a re-run with --note records a second pairing beside this one"
            )
    return lines


def _lines(result: PairResult) -> list[str]:
    pairing = result.pairing
    lines = [f"  engine: {pairing.engine.target} @ {pairing.engine.pin}"]
    lines += [f"  depends: {ref.target} @ {ref.pin}" for ref in pairing.depends]
    lines += [f"  {paired.role}: {paired.ref.target}" for paired in pairing.files]
    versions = {
        (paired.version.target, paired.version.pin): None
        for paired in pairing.files
        if paired.version is not None
    }
    lines += [f"  version: {target} @ {pin}" for target, pin in versions]
    for pin in result.pins:
        for link in pin.unfetchable:
            url = link.url or "(no URL in .gitmodules)"
            lines.append(f"  unfetchable  {link.path}  {url}  {link.sha}: {link.reason}")
    return lines
