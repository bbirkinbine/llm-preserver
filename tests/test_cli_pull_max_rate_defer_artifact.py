"""Spec 0029 criteria 4 and 9: pasting the printed follow-up completes the SAME artifact.

The review round (2026-11-30) reproduced a follow-up that named only the
deferred file: a capped pull of a small ``.gguf``, a safetensors shard
over the limit, and ``config.json`` archived into ``gguf/``, while the
follow-up's selection (the shard and the README) inferred
``hf-snapshot/``, landed the shard there, and archived a second README.
The capped re-run then kept calling the shard "not archived yet". The
follow-up is now the capped pull's own shape, so it re-plans the same
selection: everything but the shard is already archived, and the shard
lands in ``gguf/`` beside the rest. Same for a docs-only ``--whole-repo``
refusal: its one command is ``--whole-repo``, so the snapshot keeps its
one in-tree README.

Honest tiny bodies; the plain-HTTP limit is patched down to 50 bytes
(read at call time), so the paste runs a real (fake-hub) download.
``env -u`` is emulated by removing the variable before the paste.
"""

import json
from pathlib import PurePosixPath

import click
import pytest
from http_limit_shapes import (
    RERUN_CAPPED_LEAD_IN,
    RERUN_UNCAPPED_LEAD_IN,
    deferred_command_lines,
    lines_under,
    pasted_args,
    recovery_argv,
)
from huggingface_hub import constants as hf_constants
from max_rate_cli_shapes import ENV_NAME, RATE_TEXT, clear_env, command_of, install_recorder
from progress_cli_shapes import HookedHub, new_archive, reset_cli_logging, runner

from llm_preserver.cli import app

LIMIT = 50
REPO = "acme/mixed-GGUF"
GGUF = "mixed-Q4_K_M.gguf"
SHARD = "model-00001-of-00001.safetensors"
MIXED_FILES = [
    (GGUF, b"g" * 10, True),
    # Left unselected, so the every-weight question stays out of the way.
    ("mixed-Q6_K.gguf", b"h" * 10, True),
    (SHARD, b"s" * (LIMIT + 50), True),
    ("config.json", b"{}", False),
    ("README.md", b"# mixed\n", False),
]
SELECTION = ("--include", GGUF, "--include", SHARD, "--include", "config.json")


@pytest.fixture(autouse=True)
def _small_limit_and_no_inherited_cap(monkeypatch):
    clear_env(monkeypatch)
    monkeypatch.setattr(hf_constants, "MAX_HTTP_DOWNLOAD_SIZE", LIMIT)


def invoke(monkeypatch, files, argv):
    client = HookedHub(files=files, repo_id=REPO)
    install_recorder(monkeypatch, client)
    reset_cli_logging()
    return client, runner.invoke(app, argv)


def lines(result):
    out = click.unstyle(result.output)
    assert "Traceback" not in out
    return out.splitlines()


def record_paths(archive):
    model_dir = archive / "models" / "acme" / "mixed-GGUF"
    record = json.loads((model_dir / "model-record.json").read_text())
    formats = [artifact["format"] for artifact in record["artifacts"]]
    paths = [entry["path"] for artifact in record["artifacts"] for entry in artifact["files"]]
    return model_dir, formats, paths


def paste(monkeypatch, files, line):
    argv = recovery_argv(line)
    assert argv is not None, line
    monkeypatch.delenv(ENV_NAME, raising=False)  # what `env -u` does
    return invoke(monkeypatch, files, pasted_args(argv))


def test_the_pasted_follow_up_lands_the_shard_in_the_capped_pulls_artifact(tmp_path, monkeypatch):
    archive = new_archive(tmp_path)
    capped_client, capped = invoke(
        monkeypatch,
        MIXED_FILES,
        ["pull", REPO, str(archive), *SELECTION, "--yes", "--max-rate", RATE_TEXT],
    )
    capped_lines = lines(capped)
    assert capped.exit_code == 0, "\n".join(capped_lines)
    assert SHARD not in capped_client.download_calls
    (follow_up,) = deferred_command_lines(capped_lines) or [None]
    assert follow_up is not None, "\n".join(capped_lines)

    pasted_client, pasted = paste(monkeypatch, MIXED_FILES, follow_up)

    assert pasted.exit_code == 0, "\n".join(lines(pasted))
    assert pasted_client.download_calls == [SHARD]  # everything else was already archived
    model_dir, formats, paths = record_paths(archive)
    assert formats == ["gguf"], paths
    assert all(path.startswith("gguf/") for path in paths), paths
    assert any(path.endswith(SHARD) for path in paths), paths
    assert not (model_dir / "hf-snapshot").exists()
    readmes = [path for path in paths if PurePosixPath(path).name == "README.md"]
    assert len(readmes) == 1, paths


def test_after_the_follow_up_a_capped_re_run_is_a_plain_no_op(tmp_path, monkeypatch):
    archive = new_archive(tmp_path)
    base = ["pull", REPO, str(archive), *SELECTION, "--yes", "--max-rate", RATE_TEXT]
    _c, capped = invoke(monkeypatch, MIXED_FILES, base)
    capped_lines = lines(capped)
    follow_up = deferred_command_lines(capped_lines)
    rerun = lines_under(capped_lines, RERUN_CAPPED_LEAD_IN)
    assert len(follow_up) == 1 and len(rerun) == 1, "\n".join(capped_lines)
    _p, pasted = paste(monkeypatch, MIXED_FILES, follow_up[0])
    assert pasted.exit_code == 0, "\n".join(lines(pasted))

    again_client, again = invoke(monkeypatch, MIXED_FILES, [*command_of(rerun[0])[1:], "--yes"])

    again_lines = lines(again)
    assert again.exit_code == 0, "\n".join(again_lines)
    assert again_client.download_calls == []
    assert "nothing new to pull" in again_lines[-1], again_lines[-1]
    assert not any("deferred" in line for line in again_lines), "\n".join(again_lines)


# --- criterion 9: a docs-only --whole-repo refusal, pasted ------------------

SNAPSHOT_FILES = [
    ("snap-Q4_K_M.gguf", b"q" * (LIMIT + 10), True),
    ("snap-Q8_0.gguf", b"r" * (LIMIT + 20), True),
    ("README.md", b"# snapshot\n", False),
]


def test_a_pasted_whole_repo_refusal_archives_one_readme(tmp_path, monkeypatch):
    archive = new_archive(tmp_path)
    refused_client, refused = invoke(
        monkeypatch,
        SNAPSHOT_FILES,
        ["pull", REPO, str(archive), "--whole-repo", "--yes", "--max-rate", RATE_TEXT],
    )
    refused_lines = lines(refused)
    assert refused.exit_code == 2, "\n".join(refused_lines)
    assert refused_client.download_calls == []
    found = lines_under(refused_lines, RERUN_UNCAPPED_LEAD_IN)
    assert len(found) == 1, "\n".join(refused_lines)
    assert refused_lines[-1] == found[0]
    assert "--whole-repo" in (recovery_argv(found[0]) or [])

    _p, pasted = paste(monkeypatch, SNAPSHOT_FILES, found[0])

    assert pasted.exit_code == 0, "\n".join(lines(pasted))
    _model_dir, _formats, paths = record_paths(archive)
    readmes = [path for path in paths if PurePosixPath(path).name == "README.md"]
    assert len(readmes) == 1, paths
    assert sum(path.endswith(".gguf") for path in paths) == 2, paths
