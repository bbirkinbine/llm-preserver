"""``pair test``: run a pairing's declared test script offline (spec 0035).

Order of work: the archive gates (exit 1); every input check, collected
(:mod:`.checks`, exit 2 or 5); then, only when no input problem was
found, the sandbox (:mod:`.sandbox`: platform, ``bwrap`` and the probe,
exit 3); ``--plan`` stops there. Otherwise the script text is written
to a private temporary directory and run once with ``bash`` in a fresh
empty working directory (both removed afterwards), with the caller's
environment plus ``LLM_PRESERVER_PROMPT``, ``LLM_PRESERVER_ARCHIVE``,
``LLM_PRESERVER_PAIRING`` and ``LLM_PRESERVER_PRIMARY`` (absolute
paths). Its stdout is judged against the one declared match rule and
the result written into the pairing's ``tests/`` (:mod:`.store`), its
output tails redacted (:mod:`.redact`). An ``OSError`` before the script
starts (the temporary directories, ``Popen``) is an exit-3 fault,
"cannot start the test", with no result. A sandbox that reports its
start (``bwrap --json-status-fd``, :mod:`.status_fd`) and ended on its
own with no ``exit-code`` line never ran the script: exit 3, "the
sandbox did not start", with no result. stdout past 16 MiB fails the test (``output
too large``). A result that cannot be written exits 3, and the report
still carries it.

The tool judges nothing beyond the declared rule (ADR 0004 rule 11).
"""

import hashlib
import importlib.metadata
import os
import platform
import re
import shutil
import tempfile
from collections.abc import Callable
from pathlib import Path

from llm_preserver.loadtest import sandbox as sandbox_module
from llm_preserver.pairings.result_file import (
    RESULT_SCHEMA_VERSION,
    Isolation,
    MatchRule,
    Outcome,
    PairTestResult,
    PlatformInfo,
)
from llm_preserver.render import clean_text
from llm_preserver.sources.add import require_layout, require_write_gate
from llm_preserver.sources.errors import SourceEnvError
from llm_preserver.sources.models import utc_now

from .checks import CheckedTest, check_test
from .redact import redact_tail
from .request import PairTestReport, PairTestRequest
from .runner import RunOutcome, run_script
from .sandbox import Sandbox
from .status_fd import StatusChannel, parse_status
from .store import write_result

Opener = Callable[[Path], Sandbox]
"""Opens the sandbox for an archive root (resolved); raises ``SourceEnvError``."""

PACKAGE = "llm-preserver"
SCRIPT_NAME = "load-test.sh"
FAILED_EXIT_CODE = 5
OVERFLOW_REASON = "output too large"
"""The reason a run whose stdout passed 16 MiB fails (criterion 7)."""

_CAUSE_CHARS = 500


def run_pair_test(
    root: Path, request: PairTestRequest, *, plan: bool = False, opener: Opener | None = None
) -> PairTestReport:
    """Check ``request``, open the sandbox, run the script, and record the result.

    Args:
        root: The archive root (made absolute).
        request: What to run.
        plan: Run every check and the sandbox probe, then stop; write
            nothing and run no script.
        opener: Opens the sandbox; None uses
            :func:`llm_preserver.loadtest.sandbox.open_sandbox`, read at
            call time. It gets the archive root's realpath: ``bwrap``
            cannot bind a symlink over itself.

    Returns:
        The report: exit 0 for a pass or a plan, 5 for a fail or timeout,
        3 when the result could not be written (the report keeps it).

    Raises:
        PairingRefusedError: Input problems (exit 2, or 5).
        SourceError: An archive fault (exit 1), or a sandbox fault or a
            run that could not start (exit 3).
    """
    root = root.absolute()
    require_write_gate(root)
    require_layout(root)
    checked = check_test(root, request)
    open_sandbox = opener if opener is not None else sandbox_module.open_sandbox
    sandbox = open_sandbox(root.resolve())
    planned = _plan(checked, request, sandbox)
    if plan:
        return PairTestReport(
            pairing=checked.qualified_id,
            plan=planned,
            outcome=None,
            result_path=None,
            result=None,
            exit_code=0,
        )
    result = _run(root, checked, request, sandbox)
    try:
        path = write_result(checked.pairing_dir, result)
    except SourceEnvError as exc:
        return PairTestReport(
            pairing=checked.qualified_id,
            plan=planned,
            outcome=result.outcome,
            result_path=None,
            result=result,
            exit_code=exc.exit_code,
            write_error=str(exc),
        )
    return PairTestReport(
        pairing=checked.qualified_id,
        plan=planned,
        outcome=result.outcome,
        result_path=path,
        result=result,
        exit_code=0 if result.outcome == "pass" else FAILED_EXIT_CODE,
    )


def _plan(checked: CheckedTest, request: PairTestRequest, sandbox: Sandbox) -> dict[str, object]:
    script = checked.script.encode("utf-8")
    return {
        "pairing": checked.qualified_id,
        "script_bytes": len(script),
        "script_sha256": hashlib.sha256(script).hexdigest(),
        "match": checked.match.model_dump(mode="json"),
        "timeout": request.timeout,
        "isolation": dict(sandbox.isolation),
    }


def _run(
    root: Path, checked: CheckedTest, request: PairTestRequest, sandbox: Sandbox
) -> PairTestResult:
    bash = shutil.which("bash") or "/bin/bash"
    try:
        with (
            tempfile.TemporaryDirectory(prefix="llm-preserver-script-") as private,
            tempfile.TemporaryDirectory(prefix="llm-preserver-cwd-") as work,
        ):
            script = Path(private) / SCRIPT_NAME
            script.write_bytes(checked.script.encode("utf-8"))
            cwd = Path(work)
            env = {
                **os.environ,
                "LLM_PRESERVER_PROMPT": request.prompt,
                "LLM_PRESERVER_ARCHIVE": str(root),
                "LLM_PRESERVER_PAIRING": str(checked.pairing_dir),
                "LLM_PRESERVER_PRIMARY": str(checked.primary),
            }
            command = [bash, str(script)]
            status = StatusChannel() if sandbox.reports_start else None
            argv = (
                sandbox.wrap(command, cwd)
                if status is None
                else sandbox.wrap(command, cwd, status_fd=status.write_fd)
            )
            started = utc_now()
            ran = run_script(argv, cwd, env, request.timeout, status)
            finished = utc_now()
    except OSError as exc:  # the temporary directories, the script copy, the pipe, or Popen
        raise SourceEnvError(f"cannot start the test: {_os_cause(exc)}") from exc
    # bwrap writes child-pid before its mounts, so only exit-code proves
    # the command ran; a timed-out run was killed and is judged below.
    started_script = ran.status_text is None or ran.timed_out
    if not started_script and parse_status(ran.status_text or "").exit_code is None:
        raise SourceEnvError(f"the sandbox did not start: {_start_cause(ran)}")
    outcome, reason = judge(ran, checked.match, request.timeout)
    return PairTestResult(
        schema_version=RESULT_SCHEMA_VERSION,
        pairing_id=checked.pairing_dir.name,
        model_id=checked.pairing.model_id,
        engine=checked.pairing.engine,
        started_at=started,
        finished_at=finished,
        outcome=outcome,
        reason=reason,
        exit_code=ran.exit_code,
        match=checked.match,
        prompt=request.prompt,
        script=checked.script,
        stdout_tail=redact_tail("stdout", ran.stdout_tail),
        stderr_tail=redact_tail("stderr", ran.stderr_tail),
        isolation=Isolation.model_validate(dict(sandbox.isolation)),
        tool_version=_tool_version(),
        platform=PlatformInfo(os=platform.system(), machine=platform.machine()),
    )


def judge(ran: RunOutcome, match: MatchRule, timeout: int) -> tuple[Outcome, str | None]:
    """The outcome and its one-line reason (None on a pass), per criterion 7.

    A timeout wins, then a non-zero exit, then stdout past 16 MiB (which
    is never matched), then the match rule.

    Args:
        ran: How the script's run ended.
        match: The declared rule stdout must meet.
        timeout: The timeout in seconds, for the reason text.
    """
    if ran.timed_out:
        return "timeout", f"still running after {timeout} seconds; stopped"
    if ran.exit_code != 0:
        return "fail", f"the script exited with status {ran.exit_code}"
    if ran.stdout_overflow:
        return "fail", OVERFLOW_REASON
    if match.kind == "contains":
        if match.value not in ran.stdout:
            return "fail", "stdout does not contain the --expect-contains text"
    elif re.search(match.value, ran.stdout) is None:
        return "fail", "stdout has no match for the --expect-regex pattern"
    return "pass", None


def _start_cause(ran: RunOutcome) -> str:
    """The end of the sandbox's stderr, on one line: why it did not start."""
    text = redact_tail("stderr", ran.stderr_tail).strip()
    if not text:
        return f"it reported no child process (exit status {ran.exit_code})"
    return clean_text(text, single_line=True)[-_CAUSE_CHARS:]


def _os_cause(exc: OSError) -> str:
    """``exc``'s reason, with the path it names when it names one."""
    cause = exc.strerror or str(exc)
    return f"{cause}: {exc.filename}" if exc.filename else cause


def _tool_version() -> str:
    try:
        return importlib.metadata.version(PACKAGE)
    except importlib.metadata.PackageNotFoundError:
        return "unknown"
