"""Shared shapes for spec 0028 criterion 11 as amended: the over-limit recovery command.

Plain helpers, no fixtures, like ``max_rate_cli_shapes.py``. A capped
pull cannot fetch a file larger than the client's plain-HTTP limit
(``constants.MAX_HTTP_DOWNLOAD_SIZE``), so both the planning refusal and
the transfer-time stop carry a command that pulls just that file
uncapped:

    env -u LLM_PRESERVER_MAX_RATE llm-preserver pull <repo> <abs archive>
        --include <glob.escape(path)> [--revision <pinned sha>]

The ``env -u`` prefix is always there, whichever source set the cap
(second review round, 2026-11-29: the variable may be exported in the
shell the command is pasted into even when the flag set the cap);
``--revision`` only when the capped pull was revision-pinned (the same
rule ``compose_resume_hint`` follows); ``--max-rate`` never. The
command is read from where it starts in the line to the end of the line,
so a lead-in or log prefix in front of it is free to vary.

Spec 0029 keeps that one-file shape only for the undeclared-size
transfer-time stop (byte-identical, criterion 10), and adds the shapes
at the bottom of this module: a capped pull now *defers* over-limit
files, and both its follow-up and its docs-only refusal print the
capped pull's own shape without the cap (``assert_uncapped_rerun``).
"""

import glob
import shlex
from pathlib import Path

ENV_PREFIX = ["env", "-u", "LLM_PRESERVER_MAX_RATE"]
COMMAND_START = "llm-preserver pull "
ENV_START = "env -u "


def recovery_argv(line: str) -> list[str] | None:
    """The command in ``line``, shell-split, from its start to the end of the line."""
    if COMMAND_START not in line:
        return None
    start = line.index(COMMAND_START)
    # The last ``env -u`` before the command, not the first: spec 0029's
    # deferred lead-in itself says "(env -u clears ...)".
    env_at = line.rfind(ENV_START, 0, start)
    if env_at >= 0:
        start = env_at
    return shlex.split(line[start:])


def uncapped_recovery_lines(lines: list[str], hub_path: str) -> list[str]:
    """Recovery lines whose command pulls ``hub_path`` alone, with no ``--max-rate``.

    Only lines under the recovery lead-in count: an interrupted pull's
    spec 0007 resume hint can also carry ``--include`` and no cap.
    """
    pattern = glob.escape(hub_path)
    found = []
    for line in lines:
        if not line.lstrip().startswith("to pull just this file without the cap"):
            continue
        argv = recovery_argv(line)
        if argv is None or "--max-rate" in argv:
            continue
        if "--include" in argv and argv[argv.index("--include") + 1] == pattern:
            found.append(line)
    return found


def pasted_args(argv: list[str]) -> list[str]:
    """What the CLI receives when ``argv`` is pasted: ``env -u VAR`` and the program stripped.

    Composed commands never carry ``--yes`` (spec 0007); a human pasting
    one answers the size confirmation, which ``--yes`` stands in for.
    The caller removes the variable itself, as ``env -u`` would.
    """
    assert argv[:3] == ENV_PREFIX, argv
    assert argv[3] == "llm-preserver", argv
    return [*argv[4:], "--yes"]


def option_pairs(argv: list[str]) -> list[tuple[str, str]]:
    """``argv``'s ``--flag value`` pairs, sorted; an unpaired token fails the test."""
    assert len(argv) % 2 == 0, f"expected only --flag value pairs, got {argv!r}"
    pairs = list(zip(argv[::2], argv[1::2], strict=True))
    for flag, _value in pairs:
        assert flag.startswith("--"), f"unexpected token {flag!r} in {argv!r}"
    return sorted(pairs)


def assert_uncapped_recovery(
    argv: list[str],
    *,
    repo_id: str,
    archive: Path,
    hub_path: str,
    revision: str | None = None,
) -> None:
    """``argv`` pulls ``hub_path`` alone from ``repo_id`` into ``archive``, uncapped.

    The ``env -u LLM_PRESERVER_MAX_RATE`` prefix is required on every
    recovery command, flag cap or env cap alike.
    """
    assert argv[:3] == ENV_PREFIX, f"expected the env -u prefix: {argv!r}"
    argv = argv[3:]
    assert argv[:4] == ["llm-preserver", "pull", repo_id, str(archive.resolve())], argv
    expected = [("--include", glob.escape(hub_path))]
    if revision is not None:
        expected.append(("--revision", revision))
    assert option_pairs(argv[4:]) == sorted(expected), argv


# --- spec 0029: deferred files and the one uncapped command -----------------
#
# The literals below are the spec 0029 "Output contract", copied rather
# than imported so a renamed constant fails the assert that pins its
# text, not the whole module at collection. The uncapped command is the
# capped pull's OWN shape (its typed patterns or --whole-repo, and every
# replayed flag) minus --max-rate, prefixed ``env -u`` (review round,
# 2026-11-30): never a list of per-file escaped paths.

LIMIT_TEXT = "50,000,000,000"
_ENV_CLAUSE = "(env -u clears LLM_PRESERVER_MAX_RATE for this one command)"
_DEFERRED_TAIL = f"pull the deferred files without the cap {_ENV_CLAUSE}"
DEFERRED_LEAD_IN = f"after this pull has finished, {_DEFERRED_TAIL}"
PLAN_DEFERRED_LEAD_IN = f"after the capped pull above has finished, {_DEFERRED_TAIL}"
RERUN_CAPPED_LEAD_IN = "to re-run this pull capped"
RERUN_UNCAPPED_LEAD_IN = "to run this pull without the cap"
ONE_UNCAPPED_LEAD_IN = "to pull just this file without the cap"
REFUSAL_TAIL = "refused before downloading anything: run it without the cap with the command below"
HTTP_LIMIT_LOGGER = "llm_preserver.cli.pull_exec.http_limit"
WARNING_PREFIX = f"WARNING {HTTP_LIMIT_LOGGER}: "
DEFERRED_ROW_MARKER = "  — deferred: over the plain-HTTP limit"
_UNPAIRED = {"--whole-repo", "--refresh-docs", "--hf-logging", "--progress"}


def deferred_command_lines(lines: list[str], lead_in: str = DEFERRED_LEAD_IN) -> list[str]:
    """Lines carrying the spec 0029 uncapped command, under ``lead_in``."""
    return [line for line in lines if line.startswith(f"{lead_in}: ")]


def lines_under(lines: list[str], lead_in: str) -> list[str]:
    """Lines that start with ``lead_in`` followed by the command separator."""
    return [line for line in lines if line.lstrip().startswith(f"{lead_in}: ")]


def planning_warning_lines(lines: list[str]) -> list[str]:
    """The planning WARNING block's records, logger prefix stripped."""
    return [line[len(WARNING_PREFIX) :] for line in lines if line.startswith(WARNING_PREFIX)]


def assert_uncapped_rerun(
    argv: list[str],
    *,
    repo_id: str,
    archive: Path,
    include: tuple[str, ...] | list[str] = (),
    select_all: bool = False,
    revision: str | None = None,
    pairs: tuple[tuple[str, str], ...] = (),
    flags: tuple[str, ...] = (),
) -> None:
    """``argv`` is the capped pull's shape, uncapped: ``env -u``, no ``--max-rate``.

    ``include`` is the patterns as typed, in order (never escaped hub
    paths); ``--whole-repo`` replaces them for a snapshot; ``--revision``
    only when given; ``pairs`` / ``flags`` are the other replayed
    options (``--role``, ``--replace``, ``--progress``, ...).
    """
    assert argv[:3] == ENV_PREFIX, f"expected the env -u prefix: {argv!r}"
    argv = argv[3:]
    assert argv[:4] == ["llm-preserver", "pull", repo_id, str(archive.resolve())], argv
    options = argv[4:]
    assert "--max-rate" not in options, options
    expected_flags = sorted([*(["--whole-repo"] if select_all else []), *flags])
    assert sorted(part for part in options if part in _UNPAIRED) == expected_flags, options
    rest = [part for part in options if part not in _UNPAIRED]
    includes = [rest[i + 1] for i, part in enumerate(rest) if part == "--include"]
    assert includes == list(include), options
    expected = [("--include", pattern) for pattern in include]
    if revision is not None:
        expected.append(("--revision", revision))
    expected.extend(pairs)
    assert option_pairs(rest) == sorted(expected), argv


def without_revision(argv: list[str], expected: str) -> list[str]:
    """``argv`` with its ``--revision <expected>`` pin removed (it must carry exactly that)."""
    at = argv.index("--revision")
    assert argv[at + 1] == expected, argv
    return argv[:at] + argv[at + 2 :]


def without_rate(argv: list[str]) -> list[str]:
    """``argv`` with its ``--max-rate <value>`` pair removed (it must have one)."""
    at = argv.index("--max-rate")
    return argv[:at] + argv[at + 2 :]
