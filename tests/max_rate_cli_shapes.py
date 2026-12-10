"""Shared harness for the spec 0028 CLI tests (``--max-rate``).

Plain helpers, no fixtures, like ``progress_cli_shapes.py``. The hub
seam is replaced by ``ClientRecorder``, which accepts any arguments, so
a test sees exactly what the CLI built the client with: ``HubClient()``
when uncapped (criterion 5), ``HubClient(max_rate=<MaxRate>)`` when
capped. Every archive lives in ``tmp_path``; never a real one.

``llm_preserver.rate`` is imported lazily, so a moved name fails the
test that needs it rather than collection.
"""

import shlex
from typing import Any

import click
from progress_cli_shapes import REPO_ID, reset_cli_logging, runner

from llm_preserver.cli import app

ENV_NAME = "LLM_PRESERVER_MAX_RATE"
RATE_TEXT = "20M"
RATE_BYTES = 20 * 1024**2
RESUME = "to continue this pull later"
DOC_REFRESH = "to replace every changed documentation file and finish this pull"
INFO_PREFIX = "INFO llm_preserver"
TYPED = ("--include", "*Q4_K_M*", "--yes")


class ClientRecorder:
    """Stands in for ``llm_preserver.cli.HubClient``; records each build."""

    def __init__(self, client: Any) -> None:  # Any: any hub double
        self.client = client
        self.calls: list[tuple[tuple[Any, ...], dict[str, Any]]] = []  # Any: raw call args

    def __call__(self, *args: Any, **kwargs: Any) -> Any:  # Any: mirrors any signature
        self.calls.append((args, kwargs))
        return self.client


def install_recorder(monkeypatch: Any, client: Any) -> ClientRecorder:
    """Swap the CLI's hub-client seam for a recorder serving ``client``."""
    import llm_preserver.cli as cli_module

    recorder = ClientRecorder(client)
    monkeypatch.setattr(cli_module, "HubClient", recorder)
    return recorder


def max_rate(bytes_per_second: int = RATE_BYTES, text: str = RATE_TEXT) -> Any:
    """The ``MaxRate`` the CLI should hand the client."""
    from llm_preserver.rate import MaxRate

    return MaxRate(bytes_per_second=bytes_per_second, text=text)


def clear_env(monkeypatch: Any) -> None:
    """No inherited cap leaks in from the developer's shell."""
    monkeypatch.delenv(ENV_NAME, raising=False)


def pull(archive: Any, *args: str, stdin: str | None = None) -> Any:  # Any: Path / Result
    reset_cli_logging()
    return runner.invoke(app, ["pull", REPO_ID, str(archive), *args], input=stdin)


def lines_of(result: Any) -> list[str]:  # Any: click Result
    """``result.output`` alone, unstyled (stderr is already folded in, never doubled)."""
    return click.unstyle(result.output).splitlines()


def cap_info_lines(lines: list[str]) -> list[str]:
    """The criterion 4 INFO line(s): package-logger INFO naming Xet.

    Spec 0030's client-version line (``hugging face client: ... hf_xet``)
    also names Xet and prints on every transferring pull; it is not the
    cap line, so it is excluded here.
    """
    return [
        line
        for line in lines
        if line.startswith(INFO_PREFIX)
        and "xet" in line.lower()
        and "hugging face client:" not in line
    ]


def sole(found: list[str], what: str, lines: list[str]) -> str:
    """The one line found, or an AssertionError that shows the whole output."""
    assert len(found) == 1, f"expected one {what} line, got {found!r} in:\n" + "\n".join(lines)
    return found[0]


def sole_cap_line(result: Any) -> str:  # Any: click Result
    lines = lines_of(result)
    return sole(cap_info_lines(lines), "cap INFO", lines)


def sole_hint(result: Any, lead_in: str = RESUME) -> str:  # Any: click Result
    return sole(hint_lines(result, lead_in), lead_in, lines_of(result))


def command_of(line: str) -> list[str]:
    """A hint line's command, lead-in stripped and shell-split."""
    return shlex.split(line.split(": ", 1)[1])


def rate_pair_at(argv: list[str]) -> int | None:
    """Index of ``--max-rate`` when followed by its value; None when absent."""
    if "--max-rate" not in argv:
        return None
    return argv.index("--max-rate")


def without_rate_pair(argv: list[str]) -> list[str]:
    """``argv`` with its one ``--max-rate <value>`` pair removed."""
    at = rate_pair_at(argv)
    assert at is not None, argv
    return argv[:at] + argv[at + 2 :]


def normalized(argv: list[str], archive: Any) -> list[str]:  # Any: Path
    """Replace the archive's absolute path token so two archives compare."""
    resolved = str(archive.resolve())
    return ["<ARCHIVE>" if token == resolved else token for token in argv]


def hint_lines(result: Any, lead_in: str = RESUME) -> list[str]:  # Any: click Result
    return [line for line in lines_of(result) if line.startswith(f"{lead_in}: ")]
