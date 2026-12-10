"""Hub double and runners for the declared-size plain-HTTP tests (specs 0028, 0029).

Plain helpers, no fixtures, like ``max_rate_cli_shapes.py``. The double
declares sizes past the real ``MAX_HTTP_DOWNLOAD_SIZE`` (50 GB at the
lock); no bytes that large exist anywhere. A capped pull never fetches
an over-limit file: under spec 0029 it defers the file and downloads
only the honestly sized rest, or refuses before any download when only
docs would be left (spec 0028's refusal, kept for that case). Every
control that would download an over-limit file (an uncapped pull) stops
at its first download with a Ctrl-C (exit 130), which proves planning
let it through. ``MAX_HTTP_DOWNLOAD_SIZE`` is read, never patched, so
the tests hold however the implementation reaches the constant. Callers
fake free space so the disk preflight cannot refuse a 50 GB plan.

Selections: ``SELECT`` takes SMALL and BIG, so an over-limit BIG is
deferred and SMALL still downloads; ``ONLY_BIG_YES`` takes BIG alone,
so an over-limit BIG leaves only the README, which is refused.
"""

from collections import namedtuple
from dataclasses import replace
from pathlib import Path
from typing import Any

from http_limit_shapes import recovery_argv, uncapped_recovery_lines
from huggingface_hub import constants as hf_constants
from max_rate_cli_shapes import RATE_TEXT, RESUME, install_recorder, lines_of, pull
from progress_cli_shapes import HookedHub, new_archive

from llm_preserver.pull_preflight import human_size

DiskUsage = namedtuple("DiskUsage", ["total", "used", "free"])
ROOMY_DISK = DiskUsage(10**16, 0, 10**16)

LIMIT = hf_constants.MAX_HTTP_DOWNLOAD_SIZE
OVER = LIMIT + 1
SMALL = "tiny-chat-Q4_K_M.gguf"
BIG = "tiny-chat-Q8_0.gguf"
ODD = "tiny-chat-Q8_0[1].gguf"
README = "README.md"
SMALL_BYTES = b"q4 weight bytes"
README_BYTES = b"# tiny-chat quantized\n"
PATTERNS = ("--include", "*Q4_K_M*", "--include", "*Q8_0*")
SELECT = (*PATTERNS, "--yes")
ONLY_BIG = ("--include", "*Q8_0*")
ONLY_BIG_YES = (*ONLY_BIG, "--yes")


class SizedHub(HookedHub):
    """``HookedHub`` whose ``repo_info`` declares the given sizes (None = undeclared).

    ``download_error`` defaults to a Ctrl-C at the first download, so a
    pull that gets past planning ends at exit 130 with ``download_calls``
    showing it got there. Pass ``download_error=None`` to let honestly
    sized files download for real. ``files`` replaces the default
    four-file repo (spec 0029's Hy4-shaped double).
    """

    def __init__(
        self,
        declared: dict[str, int | None],
        *,
        big: str = BIG,
        files: list[tuple[str, bytes, bool]] | None = None,
        **kwargs: Any,
    ):
        if files is None:
            files = [
                (SMALL, SMALL_BYTES, True),
                (big, b"q8 weight bytes", True),
                # Left unselected, so the every-weight confirmation stays out of the way.
                ("tiny-chat-Q6_K.gguf", b"q6 weight bytes", True),
                (README, README_BYTES, False),
            ]
        kwargs.setdefault("download_error", KeyboardInterrupt())
        super().__init__(files=files, **kwargs)
        self.declared = dict(declared)

    def repo_info(self, repo_id: str, revision: str | None = None) -> Any:  # Any: RepoInfo
        info = super().repo_info(repo_id, revision)
        files = [
            replace(f, size=self.declared[f.path]) if f.path in self.declared else f
            for f in info.files
        ]
        return replace(info, files=files)


def run_capped(
    archive: Path, monkeypatch: Any, declared: dict[str, int | None], *args: str, **hub: Any
) -> tuple[SizedHub, Any]:  # Any: pytest MonkeyPatch / click Result
    """A ``--max-rate`` pull of ``args`` against a fresh ``SizedHub``."""
    client = SizedHub(declared, **hub)
    install_recorder(monkeypatch, client)
    return client, pull(archive, "--max-rate", RATE_TEXT, *args)


def run_uncapped(
    archive: Path, monkeypatch: Any, declared: dict[str, int | None], *args: str, **hub: Any
) -> tuple[SizedHub, Any]:  # Any: pytest MonkeyPatch / click Result
    """The same pull with no cap from either source."""
    client = SizedHub(declared, **hub)
    install_recorder(monkeypatch, client)
    return client, pull(archive, *args)


def fresh(parent: Path, name: str) -> Path:
    return new_archive(parent / name)


def names_size(line: str, size: int) -> bool:
    return human_size(size) in line or str(size) in line or f"{size:,}" in line


def recovery_lines(result: Any, hub_path: str) -> list[str]:  # Any: click Result
    """Lines carrying a command for ``hub_path`` alone with no ``--max-rate``."""
    return uncapped_recovery_lines(lines_of(result), hub_path)


def over_limit_mentions(result: Any, hub_path: str, size: int) -> list[str]:  # Any: Result
    """Lines that name ``hub_path`` together with its over-limit ``size``."""
    return [line for line in lines_of(result) if hub_path in line and names_size(line, size)]


def resume_line_with_cap(line: str, lead_in: str = RESUME) -> list[str]:
    """The capped command on ``line`` under ``lead_in``; fails unless it carries the cap."""
    assert line.startswith(f"{lead_in}: "), line
    argv = recovery_argv(line)
    assert argv is not None, line
    assert "--max-rate" in argv, argv
    assert argv[argv.index("--max-rate") + 1] == RATE_TEXT, argv
    return argv


def gguf_files_under(archive: Path) -> list[Path]:
    """Every weight file anywhere in the archive, staging included."""
    return sorted(archive.rglob("*.gguf"))


def model_dir_of(archive: Path) -> Path:
    return archive / "models" / "bartowski" / "tiny-chat-GGUF"


def recorded_paths(model_dir: Path) -> list[str]:
    """Every file path the model record lists, across artifacts."""
    import json

    record = json.loads((model_dir / "model-record.json").read_text())
    return [entry["path"] for artifact in record["artifacts"] for entry in artifact["files"]]
