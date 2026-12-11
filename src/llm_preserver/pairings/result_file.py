"""A ``pair test`` result file: ``tests/<YYYYMMDDTHHMMSSZ>.json`` (spec 0035 criterion 8).

One file per run that reached the script, pass or fail, written beside
the pairing it tests and never rewritten. ``pairing.json`` is not
touched: the pairing's state (``proven`` or ``recorded``) is derived
from these files on every read.

A result file may carry ``min_reader_version`` and is read the way
:func:`llm_preserver.pairings.models.load_pairing` reads a newer
``pairing.json`` (spec 0034 criterion 7): a newer file this tool can
read has its unknown fields ignored; any other newer file is reported
as newer, never as corrupt. It lives in this package because the
pairings index reads it.
"""

import json
from datetime import datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from llm_preserver.file_versions import reader_verdict
from llm_preserver.references import Reference

RESULT_SCHEMA_VERSION = 1
"""The result-file format this tool reads and writes."""

RESULTS_DIRNAME = "tests"
"""The directory under a pairing that holds its result files."""

MAX_RESULT_BYTES = 16 * 1024 * 1024
"""A result file larger than this is not read (its parts are capped far below)."""

Outcome = Literal["pass", "fail", "timeout"]
"""How a run ended (criterion 7)."""

MatchKind = Literal["contains", "regex"]
"""``contains``: case-sensitive substring; ``regex``: ``re.search``."""


class ResultReadError(Exception):
    """A result file that cannot be read or is not a valid result."""


class ResultNewerError(ResultReadError):
    """A result file that needs a newer reader than this tool."""


class MatchRule(BaseModel):
    """The declared rule stdout must meet (criterion 2).

    Attributes:
        kind: ``contains`` or ``regex``.
        value: The substring or the pattern, verbatim.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    kind: MatchKind
    value: str


class Isolation(BaseModel):
    """How the script was isolated.

    Attributes:
        mechanism: The sandbox, ``bwrap``.
        version: The sandbox program's version.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    mechanism: str
    version: str


class PlatformInfo(BaseModel):
    """Where the test ran, without a host name.

    Attributes:
        os: ``platform.system()``.
        machine: ``platform.machine()``.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    os: str
    machine: str


class PairTestResult(BaseModel):
    """The whole result file (criterion 8).

    Attributes:
        schema_version: This file's format version.
        pairing_id: The tested pairing's directory name.
        model_id: The model the pairing is filed under.
        engine: The pairing's engine ``commit`` reference, copied.
        started_at: When the script started (UTC).
        finished_at: When the run ended (UTC).
        outcome: ``pass``, ``fail`` or ``timeout``.
        reason: One line saying why a run did not pass; None on a pass.
        exit_code: The script's exit status; None on a timeout.
        match: The declared match rule.
        prompt: The ``--prompt`` text.
        script: The script text that ran.
        stdout_tail: The last 64 KiB of stdout.
        stderr_tail: The last 64 KiB of stderr.
        isolation: The sandbox and its version.
        tool_version: The installed llm-preserver version.
        platform: The operating system and machine type.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    # Strict: lax mode would read "2" as 2 (spec 0034 review).
    schema_version: int = Field(strict=True, ge=1)
    pairing_id: str
    model_id: str
    engine: Reference
    started_at: datetime
    finished_at: datetime
    outcome: Outcome
    reason: str | None
    exit_code: int | None
    match: MatchRule
    prompt: str
    script: str
    stdout_tail: str
    stderr_tail: str
    isolation: Isolation
    tool_version: str
    platform: PlatformInfo

    def to_json_text(self) -> str:
        """The canonical file text: sorted keys, indent 2, one trailing newline."""
        return json.dumps(self.model_dump(mode="json"), indent=2, sort_keys=True) + "\n"


def load_result(path: Path) -> PairTestResult:
    """Read and validate one result file.

    ``min_reader_version`` is not a model field: it is checked, then
    dropped before validation.

    Raises:
        ResultNewerError: It needs a newer reader than this tool.
        ResultReadError: It is missing, a symlink, implausibly large,
            not JSON, or not a valid result.
    """
    try:
        if path.is_symlink():
            raise ResultReadError(f"{path} is a symlink; refusing to read it")
        if path.stat().st_size > MAX_RESULT_BYTES:
            raise ResultReadError(f"{path} is implausibly large; refusing to read it")
        loaded: object = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ResultReadError(f"cannot read {path}: {exc}") from exc
    verdict = reader_verdict(loaded, RESULT_SCHEMA_VERSION)
    if verdict == "newer":
        raise _newer_error(path, loaded)
    if isinstance(loaded, dict):
        loaded = {key: value for key, value in loaded.items() if key != "min_reader_version"}
    try:
        if verdict == "readable":
            return PairTestResult.model_validate(loaded, extra="ignore")
        return PairTestResult.model_validate(loaded)
    except ValidationError as exc:
        if verdict == "readable":
            raise _newer_error(path, loaded) from exc
        errors = exc.errors(include_input=False, include_url=False)
        where = ".".join(str(part) for part in errors[0]["loc"]) if errors else "<root>"
        raise ResultReadError(
            f"{path} is not a valid result file ({len(errors)} problem(s); first at {where})"
        ) from exc


def _newer_error(path: Path, loaded: object) -> ResultNewerError:
    """The "newer than this tool, upgrade" report for ``path``."""
    claimed = loaded.get("schema_version") if isinstance(loaded, dict) else None
    return ResultNewerError(
        f"{path} has schema_version {claimed}, newer than this tool's "
        f"{RESULT_SCHEMA_VERSION}; upgrade llm-preserver to read it"
    )
