"""Spec 0029 criteria 4 and 5 through the REAL client: the printed commands converge.

A capped pull of ``weights/*`` with ``weights/big.gguf`` declared over
the (patched, 50-byte) plain-HTTP limit fetches only the two small
files and exits 0. Pasting its last line, the deferred command, after
the pull finished (``env -u`` emulated by removing the variable, the
limit lifted to stand in for the uncapped Xet path) fetches only the big
file. The capped re-run line is then a plain no-op. Every file goes over
the wire exactly once. The follow-up is the capped pull's own shape
(``--include weights/*``) without the cap, so everything else it
selects is already archived and only the big file transfers. Replaces
0028's declared-path paste-in-order test, whose capped pull refused.
"""

import click
import pytest
from hf_offline_shapes import COMMIT, install_offline_hub
from hf_offline_shapes import REPO_ID as PROBE_REPO
from http_limit_probe import (
    BIG,
    CAP,
    LIMIT,
    MultiFileEndpoint,
    capped_argv,
    install_probe,
    probe_pull,
    three_files,
)
from http_limit_shapes import (
    DEFERRED_LEAD_IN,
    RERUN_CAPPED_LEAD_IN,
    assert_uncapped_rerun,
    pasted_args,
    recovery_argv,
)
from huggingface_hub import constants as hf_constants
from max_rate_cli_shapes import ENV_NAME, clear_env, command_of, lines_of
from progress_cli_shapes import new_archive

SMALL_FILES = ["weights/a.gguf", "weights/c.gguf"]


@pytest.fixture(autouse=True)
def _no_inherited_cap(monkeypatch):
    clear_env(monkeypatch)


def ok(result):
    out = click.unstyle(result.output)
    assert result.exit_code == 0, out
    assert "Traceback" not in out
    return lines_of(result)


def test_the_capped_pull_then_the_deferred_command_fetch_every_file_exactly_once(
    tmp_path, monkeypatch
):
    files = three_files()
    endpoint = MultiFileEndpoint(files)
    install_probe(monkeypatch, files, undeclared=())
    archive = new_archive(tmp_path)
    with install_offline_hub(tmp_path, monkeypatch, endpoint):
        monkeypatch.setattr(hf_constants, "MAX_HTTP_DOWNLOAD_SIZE", LIMIT)
        capped = ok(probe_pull(capped_argv(archive, "--max-rate", CAP)))
        assert sorted(endpoint.gets) == SMALL_FILES  # the big file was deferred, not fetched
        rerun_line, deferred_line = capped[-2:]
        assert rerun_line.startswith(f"{RERUN_CAPPED_LEAD_IN}: "), rerun_line
        assert deferred_line.startswith(f"{DEFERRED_LEAD_IN}: "), deferred_line
        deferred = recovery_argv(deferred_line)
        assert deferred is not None
        assert_uncapped_rerun(
            revision=COMMIT,
            argv=deferred,
            repo_id=PROBE_REPO,
            archive=archive,
            include=["weights/*"],
        )

        monkeypatch.setattr(hf_constants, "MAX_HTTP_DOWNLOAD_SIZE", 10**12)
        monkeypatch.delenv(ENV_NAME, raising=False)  # what `env -u` does
        ok(probe_pull(pasted_args(deferred)))
        assert sorted(endpoint.gets) == sorted([*SMALL_FILES, BIG])

        monkeypatch.setattr(hf_constants, "MAX_HTTP_DOWNLOAD_SIZE", LIMIT)
        rerun = ok(probe_pull([*command_of(rerun_line)[1:], "--yes"]))

    assert sorted(endpoint.gets) == sorted([*SMALL_FILES, BIG])  # the re-run fetched nothing
    assert "nothing new to pull" in rerun[-1], rerun[-1]
    assert not any("deferred" in line for line in rerun), "\n".join(rerun)
    archived = {p.name for p in (archive / "models").rglob("*.gguf")}
    assert archived == {"a.gguf", "big.gguf", "c.gguf"}
    assert not list((archive / ".staging").rglob("*.gguf"))


def test_the_capped_pull_alone_leaves_only_the_big_file_unarchived(tmp_path, monkeypatch):
    """The first half alone: exit 0, two files archived, nothing staged for the paste to clear."""
    files = three_files()
    endpoint = MultiFileEndpoint(files)
    install_probe(monkeypatch, files, undeclared=())
    archive = new_archive(tmp_path)
    with install_offline_hub(tmp_path, monkeypatch, endpoint):
        monkeypatch.setattr(hf_constants, "MAX_HTTP_DOWNLOAD_SIZE", LIMIT)
        ok(probe_pull(capped_argv(archive, "--max-rate", CAP)))

    assert BIG not in endpoint.gets
    archived = {p.name for p in (archive / "models").rglob("*.gguf")}
    assert archived == {"a.gguf", "c.gguf"}
    assert not list((archive / ".staging").rglob("*.gguf"))
