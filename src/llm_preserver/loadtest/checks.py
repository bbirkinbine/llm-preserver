"""``pair test`` inputs, checked before anything runs (spec 0035 criterion 6).

Like ``pair add``, every input problem is collected (:class:`Findings`)
and one :class:`PairingRefusedError` lists them all: exit 2 for an
input problem, 5 when any is 5. A pairing a newer tool wrote raises
:class:`SourceArchiveError` at once (exit 1, upgrade).

Checked here: the qualified pairing id, ``OWNER/REPO/PAIRING_ID`` or
``@NAMESPACE/NAME/PAIRING_ID`` (spec 0037 criterion 6; its last part
never starts with ``.``), and its ``pairing.json``; the script (readable, non-empty,
at most :data:`MAX_SCRIPT_BYTES` read, UTF-8);
exactly one ``--expect-*`` flag, a regex that compiles, and a rule that
is neither empty nor already met by the prompt (criterion 2: an engine
echoing the prompt would pass);
``--timeout`` above zero; a prompt of at most :data:`MAX_PROMPT_BYTES`
(it travels in an environment variable; empty is allowed); a secret-scan
hit in the script or the prompt (``pair add``'s scanner, named by input
and line, never by value); and every paired model file
(:mod:`.paired_files`, code 5).
"""

import re
from dataclasses import dataclass
from pathlib import Path

from llm_preserver.pairings.checks import check_secrets
from llm_preserver.pairings.models import (
    PairingFile,
    PairingNewerError,
    PairingReadError,
    load_pairing,
)
from llm_preserver.pairings.paths import model_pairings_dir
from llm_preserver.pairings.problems import Findings, PairingRefusedError
from llm_preserver.pairings.produced_files import archived_file_path
from llm_preserver.pairings.result_file import MatchRule
from llm_preserver.sources.errors import SourceArchiveError

from .paired_files import check_paired_files
from .request import PairTestRequest

MAX_SCRIPT_BYTES = 1024 * 1024
"""A test script larger than this is refused."""

MAX_PROMPT_BYTES = 64 * 1024
"""A prompt longer than this (UTF-8) is refused: it travels in an environment variable."""

SCAN_HIT_REMEDY = (
    "remove it and run again; the script and prompt are kept in the test result, "
    "so have the script read a credential from the environment or a file instead"
)
"""What a secret-scan hit in the script or prompt tells the human."""

_ID_FORM = (
    "name the pairing as OWNER/REPO/PAIRING_ID, or @NAMESPACE/NAME/PAIRING_ID for one "
    "filed under a produced id, the form `status` and `pair list` print"
)


@dataclass(frozen=True)
class CheckedTest:
    """A request whose inputs passed every check.

    Attributes:
        qualified_id: ``OWNER/REPO/PAIRING_ID`` or
            ``@NAMESPACE/NAME/PAIRING_ID``, as given.
        pairing_dir: The pairing's directory (absolute when the root is).
        pairing: Its ``pairing.json``.
        primary: The primary file's path in the archive (inside the
            version directory for a produced version's file).
        script: The script text, read once.
        match: The declared match rule.
    """

    qualified_id: str
    pairing_dir: Path
    pairing: PairingFile
    primary: Path
    script: str
    match: MatchRule


def check_test(root: Path, request: PairTestRequest) -> CheckedTest:
    """Check every input of ``request``; refuse with every problem at once.

    Args:
        root: The archive root.
        request: What to run.

    Returns:
        The checked inputs.

    Raises:
        PairingRefusedError: Any input problem (exit 2, or 5).
        SourceArchiveError: The pairing needs a newer tool (exit 1).
    """
    findings = Findings()
    found = _find_pairing(root, request.pairing, findings)
    script = _read_script(request.script, findings)
    match = _match_rule(request, findings)
    _check_timeout(request.timeout, findings)
    _check_prompt(request.prompt, findings)
    check_secrets(
        [(str(request.script), script), ("--prompt", request.prompt)],
        findings,
        remedy=SCAN_HIT_REMEDY,
    )
    if found is not None:
        check_paired_files(root, found[1], findings)
    if findings.problems or found is None or script is None or match is None:
        raise PairingRefusedError(findings.problems, next_steps=findings.next_steps)
    pairing_dir, pairing, primary = found
    return CheckedTest(
        qualified_id=request.pairing,
        pairing_dir=pairing_dir,
        pairing=pairing,
        primary=primary,
        script=script,
        match=match,
    )


def _find_pairing(
    root: Path, qualified: str, findings: Findings
) -> tuple[Path, PairingFile, Path] | None:
    parts = qualified.split("/")
    if len(parts) != 3 or not all(parts) or parts[2].startswith(".") or "\\" in parts[2]:
        # A leading dot is never a pairing: ``.``, ``..``, or a ``.tmp-<pid>``
        # a crashed ``pair add`` left, whose results no listing would show.
        findings.add(2, qualified, _ID_FORM)
        return None
    try:
        home = model_pairings_dir(root, f"{parts[0]}/{parts[1]}")
    except ValueError as exc:
        findings.add(2, qualified, f"{exc}; {_ID_FORM}")
        return None
    directory = home / parts[2]
    if directory.is_symlink() or not directory.is_dir():
        findings.add(2, qualified, "no such pairing in this archive; `pair list` names them")
        return None
    try:
        pairing = load_pairing(directory)
    except PairingNewerError as exc:
        raise SourceArchiveError(str(exc)) from exc
    except PairingReadError as exc:
        findings.add(2, qualified, f"the pairing cannot be read: {exc}")
        return None
    try:
        primary = archived_file_path(root, pairing.primary().ref.target)
    except ValueError as exc:
        findings.add(2, qualified, f"its primary file reference cannot be resolved: {exc}")
        return None
    return directory, pairing, primary


def _read_script(script: Path, findings: Findings) -> str | None:
    name = str(script)
    try:
        # Read at most one byte past the cap: a FIFO or /dev/stdin stats as 0 bytes.
        with script.open("rb") as handle:
            data = handle.read(MAX_SCRIPT_BYTES + 1)
        if len(data) > MAX_SCRIPT_BYTES:
            findings.add(2, name, f"larger than {MAX_SCRIPT_BYTES} bytes")
            return None
        text = data.decode("utf-8")
    except OSError as exc:
        findings.add(2, name, f"cannot read the script: {exc.strerror or exc}")
        return None
    except UnicodeDecodeError:
        findings.add(2, name, "the script is not UTF-8 text")
        return None
    if not text:
        findings.add(2, name, "the script is empty")
        return None
    return text


def _match_rule(request: PairTestRequest, findings: Findings) -> MatchRule | None:
    prompt = request.prompt
    given = [
        (kind, value)
        for kind, value in (("contains", request.expect_contains), ("regex", request.expect_regex))
        if value is not None
    ]
    if len(given) != 1:
        findings.add(
            2,
            "--expect-contains/--expect-regex",
            f"give exactly one of --expect-contains or --expect-regex, found {len(given)}",
        )
        return None
    kind, value = given[0]
    flag = f"--expect-{kind}"
    if not value:
        findings.add(2, flag, "the value is empty, so it would match any output; give the answer")
        return None
    if kind == "regex":
        try:
            pattern = re.compile(value)
        except re.error as exc:
            findings.add(2, flag, f"the pattern does not compile: {exc}")
            return None
        met = pattern.search(prompt) is not None
    else:
        met = value in prompt
    if met:
        findings.add(
            2,
            flag,
            "the prompt itself already matches the rule, so an engine that only echoes "
            "the prompt would pass; match on something only an answer contains",
        )
        return None
    return MatchRule(kind="contains" if kind == "contains" else "regex", value=value)


def _check_timeout(timeout: int, findings: Findings) -> None:
    if timeout <= 0:
        findings.add(2, "--timeout", f"must be a positive number of seconds, got {timeout}")


def _check_prompt(prompt: str, findings: Findings) -> None:
    try:
        size = len(prompt.encode("utf-8"))
    except UnicodeEncodeError:  # undecodable argv bytes arrive as lone surrogates
        findings.add(2, "--prompt", "the prompt is not UTF-8 text")
        return
    if size > MAX_PROMPT_BYTES:
        findings.add(
            2,
            "--prompt",
            f"the prompt is {size} bytes, over the {MAX_PROMPT_BYTES}-byte limit "
            "(it travels in an environment variable)",
        )
