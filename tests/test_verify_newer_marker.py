"""A full verify on a newer-marker archive writes no manifests (criterion 6a).

``verify`` is a read, so it passes the read gate on a marker whose
``schema_version`` is newer than this tool when ``min_reader_version``
is not. But a full verify normally rewrites each model's
``manifest-sha256.txt``; on such an archive it must not, because a read
must not write files in a format the tool may not know. It says so
("manifests not rewritten", per the plan). Its verdicts are unchanged.

The control — a full verify *does* replace a stale sidecar on an
archive this tool knows — is pinned in ``test_cli_verify_manifest.py``.

Expected red (test-first): verify still applies the strict write gate,
so it refuses the archive at exit 1 (behavior-level AssertionError).
"""

import hashlib
import json
from collections.abc import Callable
from pathlib import Path

import click
from typer.testing import CliRunner

from llm_preserver.archive import SCHEMA_VERSION, init_archive
from llm_preserver.cli import app
from llm_preserver.pull_record import MANIFEST_FILENAME

runner = CliRunner()

PAYLOAD_REL = "gguf/tiny-chat-Q4_K_M.gguf"
PAYLOAD = b"good payload bytes"
STALE_MANIFEST = "0" * 64 + "  stale-line.bin\n"


def test_full_verify_leaves_manifests_alone_on_a_newer_marker_and_says_so(
    tmp_path: Path,
    write_model: Callable[..., Path],
    sample_record_dict: Callable[..., dict],
) -> None:
    archive = tmp_path / "archive"
    init_archive(archive)
    record = sample_record_dict()
    record["artifacts"][0]["files"] = [
        {
            "path": PAYLOAD_REL,
            "sha256": hashlib.sha256(PAYLOAD).hexdigest(),
            "size": len(PAYLOAD),
            "source": "original",
        }
    ]
    model_dir = write_model(archive, record)
    (model_dir / PAYLOAD_REL).parent.mkdir(parents=True, exist_ok=True)
    (model_dir / PAYLOAD_REL).write_bytes(PAYLOAD)
    (model_dir / MANIFEST_FILENAME).write_text(STALE_MANIFEST, encoding="utf-8")
    newer = {"tool": "llm-preserver", "schema_version": SCHEMA_VERSION + 1, "min_reader_version": 2}
    (archive / "archive.json").write_text(json.dumps(newer), encoding="utf-8")

    result = runner.invoke(app, ["verify", str(archive)])

    output = click.unstyle(result.output).lower()
    assert result.exit_code == 0, output
    assert "valid" in output  # the payload was still hashed and judged
    assert (model_dir / MANIFEST_FILENAME).read_text(encoding="utf-8") == STALE_MANIFEST
    assert "manifest" in output
    assert "not rewritten" in output
