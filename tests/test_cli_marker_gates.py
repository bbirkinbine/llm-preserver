"""Every command is wired to the right marker gate (spec 0031 criterion 6a).

The gate rules are pinned once in ``test_archive_marker_gates.py``; this
is the one wiring test per command. On a marker newer than this tool
whose ``min_reader_version`` (2) is not, the reads (``status``,
``show``, ``verify``, ``views``, ``sources list``) work, and the writes
(``pull``, ``remove``, ``migrate``, ``discover``, ``init`` on an
existing archive, ``sources add`` / ``sync``) are refused at exit 1
naming the upgrade, with the archive untouched.

The write rows that exist today pass already (today's gate refuses
everything newer) and must keep passing; the read rows and the new
``sources`` rows are the red.
"""

import json
from collections.abc import Callable
from pathlib import Path

import click
import pytest
from typer.testing import CliRunner

from llm_preserver.archive import SCHEMA_VERSION, init_archive
from llm_preserver.cli import app

runner = CliRunner()

PAYLOAD_REL = "gguf/tiny-chat-Q4_K_M.gguf"
PAYLOAD = b"abc"


def payload_record(sample_record_dict: Callable[..., dict]) -> dict:
    record = sample_record_dict()
    record["artifacts"][0]["files"] = [
        {"path": PAYLOAD_REL, "sha256": "0" * 64, "size": len(PAYLOAD), "source": "original"}
    ]
    return record


@pytest.fixture
def newer_archive(
    tmp_path: Path,
    write_model: Callable[..., Path],
    sample_record_dict: Callable[..., dict],
    monkeypatch: pytest.MonkeyPatch,
) -> Path:
    """One model with its payload, under a marker newer than this tool."""
    monkeypatch.delenv("LLM_PRESERVER_ARCHIVE", raising=False)
    monkeypatch.delenv("LLM_PRESERVER_MAX_RATE", raising=False)
    archive = tmp_path / "archive"
    init_archive(archive)
    model_dir = write_model(archive, payload_record(sample_record_dict))
    (model_dir / PAYLOAD_REL).parent.mkdir(parents=True)
    (model_dir / PAYLOAD_REL).write_bytes(PAYLOAD)
    marker = {
        "tool": "llm-preserver",
        "schema_version": SCHEMA_VERSION + 1,
        "min_reader_version": 2,
    }
    (archive / "archive.json").write_text(json.dumps(marker), encoding="utf-8")
    return archive


def upstream_url(tmp_path: Path) -> str:
    # Never created: a write that slipped past the gate would fail on
    # the fetch locally, never reach a network.
    return (tmp_path / "upstreams" / "example.test" / "acme" / "engine.git").as_uri()


READS: dict[str, Callable[[Path, Path], list[str]]] = {
    "status": lambda root, tmp: ["status", str(root)],
    "show": lambda root, tmp: ["show", "acme/tiny-chat", str(root)],
    "verify": lambda root, tmp: ["verify", "--quick", str(root)],
    "views": lambda root, tmp: ["views", str(root), "--dest", str(tmp / "views")],
    "sources list": lambda root, tmp: ["sources", "list", str(root)],
}
WRITES: dict[str, Callable[[Path, Path], list[str]]] = {
    "pull": lambda root, tmp: ["pull", "acme/tiny-chat", str(root)],
    "remove": lambda root, tmp: ["remove", "acme/tiny-chat", str(root), "--yes"],
    "migrate": lambda root, tmp: ["migrate", str(root), "--yes"],
    "discover": lambda root, tmp: ["discover", "tiny chat", str(root)],
    "init": lambda root, tmp: ["init", str(root)],
    "sources add": lambda root, tmp: ["sources", "add", upstream_url(tmp), str(root)],
    "sources sync": lambda root, tmp: ["sources", "sync", str(root)],
}


def use_file_policy(monkeypatch: pytest.MonkeyPatch) -> None:
    from sources_shapes import file_policy

    monkeypatch.setattr("llm_preserver.cli.sources_cmd.URL_POLICY", file_policy())


@pytest.mark.parametrize(
    ("command", "gate"),
    [(name, "read") for name in READS] + [(name, "write") for name in WRITES],
)
def test_reads_pass_and_writes_are_refused_on_a_newer_marker_with_min_reader_two(
    newer_archive: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    command: str,
    gate: str,
) -> None:
    if command.startswith("sources"):
        use_file_policy(monkeypatch)
    argv = {**READS, **WRITES}[command](newer_archive, tmp_path)
    marker_before = (newer_archive / "archive.json").read_bytes()
    models_before = sorted(p.name for p in (newer_archive / "models").rglob("*"))

    result = runner.invoke(app, argv)

    output = click.unstyle(result.output)
    if gate == "read":
        assert result.exit_code == 0, output
        assert "upgrade" not in output.lower()
    else:
        assert result.exit_code == 1, output
        assert "upgrade" in output.lower()
        assert not (newer_archive / "sources").exists()
        assert sorted(p.name for p in (newer_archive / "models").rglob("*")) == models_before
    assert (newer_archive / "archive.json").read_bytes() == marker_before
