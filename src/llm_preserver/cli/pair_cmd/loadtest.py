"""``pair test OWNER/REPO/PAIRING_ID --script FILE --prompt TEXT ... [ARCHIVE]`` (spec 0035).

Criteria 1 and 10: the flags map one to one onto
:class:`~llm_preserver.loadtest.request.PairTestRequest`. Options are
plain ``str``/``int`` so every check stays in the library and is
reported with the others. Exit 0: passed (or a clean ``--plan``); 5:
the test ran and failed or timed out (the result is written); 2, 1 and
3 as for ``pair add`` and the sandbox; 3 also when the result cannot be
written, with the result still in the envelope's ``data``.
"""

import signal
from pathlib import Path
from typing import Annotated

import typer

from llm_preserver.cli.app import ArchivePath
from llm_preserver.cli.pair_cmd import pair_app
from llm_preserver.cli.pull_exec.termination import Terminated
from llm_preserver.cli.sources_cmd.add import JsonOption
from llm_preserver.cli.sources_cmd.output import Outcome, run_command
from llm_preserver.loadtest.request import PairTestReport, PairTestRequest
from llm_preserver.loadtest.run import run_pair_test
from llm_preserver.pairings.checks import PairingRefusedError

SCHEMA = "llm-preserver.pair.test/1"
DEFAULT_TIMEOUT_SECONDS = 3600
_STOPPED = "any test processes were ended and no result was written"


@pair_app.command("test")
def loadtest_command(
    pairing: Annotated[
        str,
        typer.Argument(
            help="The pairing's qualified id, OWNER/REPO/PAIRING_ID, or "
            "@NAMESPACE/NAME/PAIRING_ID for a pairing filed under a produced id."
        ),
    ],
    path: ArchivePath,
    script: Annotated[
        Path, typer.Option("--script", help="The bash test script; read once, run offline.")
    ],
    prompt: Annotated[
        str, typer.Option("--prompt", help="Passed to the script as LLM_PRESERVER_PROMPT.")
    ],
    expect_contains: Annotated[
        str | None,
        typer.Option("--expect-contains", help="Pass when stdout contains TEXT (case-sensitive)."),
    ] = None,
    expect_regex: Annotated[
        str | None,
        typer.Option("--expect-regex", help="Pass when Python's re.search finds PATTERN."),
    ] = None,
    timeout: Annotated[
        int, typer.Option("--timeout", help="Seconds before the run is stopped.")
    ] = DEFAULT_TIMEOUT_SECONDS,
    plan: Annotated[
        bool,
        typer.Option("--plan", help="Run every check and the sandbox probe; run no script."),
    ] = False,
    json_output: JsonOption = False,
) -> None:
    """Run a pairing's test script once with the network denied, and record the result.

    Linux only: the script runs under bubblewrap (bwrap) with only the
    loopback interface, the archive read-only, and host daemon sockets
    hidden. It gets LLM_PRESERVER_PROMPT, LLM_PRESERVER_ARCHIVE,
    LLM_PRESERVER_PAIRING and LLM_PRESERVER_PRIMARY. It passes when it
    exits 0 and stdout meets the one --expect-* rule. Every run that
    reaches the script, pass or fail, writes a result file into the
    pairing's tests/ directory.
    """
    request = PairTestRequest(
        pairing=pairing,
        script=script,
        prompt=prompt,
        expect_contains=expect_contains,
        expect_regex=expect_regex,
        timeout=timeout,
    )

    def body() -> Outcome:
        try:
            report = run_pair_test(path, request, plan=plan)
        except Terminated as exc:
            # Caught here, not in run_command, whose wording is about fetches.
            name = signal.Signals(exc.signum).name
            return Outcome(message=f"stopped by {name}; {_STOPPED}", exit_code=128 + exc.signum)
        except KeyboardInterrupt:
            return Outcome(message=f"interrupted; {_STOPPED}", exit_code=130)
        except PairingRefusedError as exc:
            return Outcome(
                message=f"refusing the test: {len(exc.problems)} problem(s)",
                data={"problems": [problem.to_dict() for problem in exc.problems]},
                lines=[f"  {problem.input}: {problem.detail}" for problem in exc.problems],
                exit_code=exc.exit_code,
                next_steps=exc.next_steps,
            )
        return Outcome(
            message=_message(report),
            data=report.to_dict(),
            lines=_lines(report),
            exit_code=report.exit_code,
        )

    run_command(SCHEMA, json_output, body)


def _message(report: PairTestReport) -> str:
    if report.result is None:
        return f"plan: would test pairing {report.pairing}; nothing ran"
    if report.write_error is not None:
        return (
            f"test {report.outcome} for pairing {report.pairing}, but the result was not "
            f"written: {report.write_error}"
        )
    return f"test {report.outcome} for pairing {report.pairing}; result at {report.result_path}"


def _lines(report: PairTestReport) -> list[str]:
    plan = report.plan
    lines = [
        f"  script: {plan['script_bytes']} bytes, sha256 {plan['script_sha256']}",
        f"  timeout: {plan['timeout']} seconds",
    ]
    result = report.result
    if result is not None:
        lines.append(f"  exit code: {result.exit_code}")
        if result.reason is not None:
            lines.append(f"  reason: {result.reason}")
    return lines
