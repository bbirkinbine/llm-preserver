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
    env_at = line.find(ENV_START)
    if 0 <= env_at < start:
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
