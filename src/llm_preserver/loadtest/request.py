"""A ``pair test`` request and its report (spec 0035 criteria 1, 10).

:class:`PairTestRequest` is what the human or agent declared;
:class:`PairTestReport` is what :func:`llm_preserver.loadtest.run.run_pair_test`
did, and its ``to_dict()`` is the ``--json`` envelope's ``data``.
"""

from dataclasses import dataclass
from pathlib import Path

from llm_preserver.pairings.result_file import PairTestResult


@dataclass(frozen=True)
class PairTestRequest:
    """A ``pair test`` request, as declared.

    Attributes:
        pairing: The qualified pairing id, ``OWNER/REPO/PAIRING_ID``.
        script: The test script's path; read once.
        prompt: Passed to the script as ``LLM_PRESERVER_PROMPT``.
        expect_contains: Pass when stdout contains this text.
        expect_regex: Pass when ``re.search`` finds this pattern in stdout.
        timeout: Whole seconds before the run is stopped.
    """

    pairing: str
    script: Path
    prompt: str
    expect_contains: str | None
    expect_regex: str | None
    timeout: int


@dataclass(frozen=True)
class PairTestReport:
    """What ``run_pair_test`` did; ``to_dict()`` is the envelope's ``data``.

    Attributes:
        pairing: The qualified pairing id.
        plan: ``{pairing, script_bytes, script_sha256, match, timeout,
            isolation}``, filled on every run.
        outcome: ``pass``, ``fail`` or ``timeout``; None for ``--plan``.
        result_path: The written result file; None for ``--plan``.
        result: The result file's content; None for ``--plan``.
        exit_code: The process exit code (0 pass or plan, 5 fail or
            timeout, 3 when the result could not be written).
        write_error: Why the result could not be written; None when it
            was (or for ``--plan``).
    """

    pairing: str
    plan: dict[str, object]
    outcome: str | None
    result_path: Path | None
    result: PairTestResult | None
    exit_code: int
    write_error: str | None = None

    def to_dict(self) -> dict[str, object]:
        """The envelope's ``data``: ``{pairing, plan, outcome, result_path, result}``."""
        return {
            "pairing": self.pairing,
            "plan": self.plan,
            "outcome": self.outcome,
            "result_path": str(self.result_path) if self.result_path is not None else None,
            "result": self.result.model_dump(mode="json") if self.result is not None else None,
        }
