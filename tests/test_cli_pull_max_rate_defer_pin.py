"""Spec 0029 criterion 4: the uncapped follow-up is pinned to the archived commit.

Review round 2 (Brian, 2026-11-30): the follow-up re-plans the capped
pull's whole selection, so an upstream re-upload of any weight the
capped run archived would stop it at the immutability check (exit 5),
and no printed command could then fetch the deferred files. Pinning it
to the commit the archived files are recorded at fetches the deferred
shards from the same tree as their siblings, and passes the
``--revision`` guard by construction.
"""

import shutil

import click
import pytest
from fake_hub import FULL_COMMIT_HASH
from http_limit_shapes import DEFERRED_LEAD_IN, PLAN_DEFERRED_LEAD_IN, recovery_argv
from http_limit_sized_hub import BIG, OVER, ROOMY_DISK, SELECT, SMALL, SizedHub, fresh
from max_rate_cli_shapes import RATE_TEXT, clear_env, install_recorder, pull

from llm_preserver.records import load_record

NEW_COMMIT = "b" * 40


@pytest.fixture(autouse=True)
def _no_inherited_cap_and_room_on_disk(monkeypatch):
    clear_env(monkeypatch)
    monkeypatch.setattr(shutil, "disk_usage", lambda _path: ROOMY_DISK)


class MovedHub(SizedHub):
    """The default branch moved to NEW_COMMIT with a re-uploaded SMALL; the old commit stays."""

    def __init__(self, old: SizedHub, new: SizedHub):
        self._old = old
        self._new = new

    def __getattr__(self, name):
        return getattr(self._new, name)

    def repo_info(self, repo_id, revision=None):
        if revision == FULL_COMMIT_HASH:
            return self._old.repo_info(repo_id, revision)
        return self._new.repo_info(repo_id, revision)

    def download(self, repo_id, filename, revision, dest_dir, progress=None):
        source = self._old if revision == FULL_COMMIT_HASH else self._new
        return source.download(repo_id, filename, revision, dest_dir, progress=progress)


def last_line_with(result, lead_in):
    lines = [ln for ln in click.unstyle(result.output).splitlines() if ln.startswith(lead_in)]
    assert lines, click.unstyle(result.output)
    return lines[-1]


def revision_of(argv):
    return argv[argv.index("--revision") + 1] if "--revision" in argv else None


def test_the_follow_up_is_pinned_to_the_commit_the_capped_pull_recorded(tmp_path, monkeypatch):
    archive = fresh(tmp_path, "pinned")
    install_recorder(monkeypatch, SizedHub({BIG: OVER}, download_error=None))

    result = pull(archive, "--max-rate", RATE_TEXT, *SELECT)

    assert result.exit_code == 0, click.unstyle(result.output)
    argv = recovery_argv(last_line_with(result, DEFERRED_LEAD_IN))
    assert revision_of(argv) == FULL_COMMIT_HASH


def test_the_pinned_follow_up_archives_the_deferred_shard_after_upstream_moved(
    tmp_path, monkeypatch
):
    archive = fresh(tmp_path, "moved")
    install_recorder(monkeypatch, SizedHub({BIG: OVER}, download_error=None))
    first = pull(archive, "--max-rate", RATE_TEXT, *SELECT)
    assert first.exit_code == 0, click.unstyle(first.output)
    argv = recovery_argv(last_line_with(first, DEFERRED_LEAD_IN))

    old = SizedHub({}, download_error=None)
    reuploaded = [
        (SMALL, b"q4 weight bytes, re-uploaded", True),
        (BIG, b"q8 weight bytes", True),
        ("tiny-chat-Q6_K.gguf", b"q6 weight bytes", True),
        ("README.md", b"# tiny-chat\n", False),
    ]
    new = SizedHub({}, download_error=None, files=reuploaded, commit=NEW_COMMIT)
    install_recorder(monkeypatch, MovedHub(old, new))
    second = pull(archive, *argv[argv.index("pull") + 3 :], "--yes")

    assert second.exit_code == 0, click.unstyle(second.output)
    record = load_record(archive / "models" / "bartowski" / "tiny-chat-GGUF")
    recorded = {entry.path for artifact in record.artifacts for entry in artifact.files}
    assert f"gguf/{BIG}" in recorded


def test_a_no_op_re_pull_pins_the_follow_up_to_the_recorded_commit(tmp_path, monkeypatch):
    archive = fresh(tmp_path, "noop")
    install_recorder(monkeypatch, SizedHub({BIG: OVER}, download_error=None))
    assert pull(archive, "--max-rate", RATE_TEXT, *SELECT).exit_code == 0

    install_recorder(monkeypatch, SizedHub({BIG: OVER}, download_error=None))
    again = pull(archive, "--max-rate", RATE_TEXT, *SELECT)

    assert again.exit_code == 0, click.unstyle(again.output)
    argv = recovery_argv(last_line_with(again, DEFERRED_LEAD_IN))
    assert revision_of(argv) == FULL_COMMIT_HASH


def test_the_plan_follow_up_is_pinned_to_the_hub_commit_the_pull_will_record(tmp_path, monkeypatch):
    archive = fresh(tmp_path, "plan")
    install_recorder(monkeypatch, SizedHub({BIG: OVER}, download_error=None))

    result = pull(archive, "--plan", "--max-rate", RATE_TEXT, *SELECT)

    assert result.exit_code == 0, click.unstyle(result.output)
    argv = recovery_argv(last_line_with(result, PLAN_DEFERRED_LEAD_IN))
    assert revision_of(argv) == FULL_COMMIT_HASH


def test_an_interactive_plan_that_would_be_refused_prints_one_command(tmp_path, monkeypatch):
    """Review round 2: the capped resume line must not precede the one uncapped command."""
    archive = fresh(tmp_path, "plan-refused")
    install_recorder(monkeypatch, SizedHub({BIG: OVER}, download_error=None))

    result = pull(archive, "--plan", "--max-rate", RATE_TEXT, stdin="*Q8_0*\n")

    assert result.exit_code == 0, click.unstyle(result.output)
    out = click.unstyle(result.output)
    assert "to continue this pull later" not in out, out
    assert out.count("to run this pull without the cap: env -u") == 1, out


def test_a_no_op_pins_to_its_own_artifacts_commit_not_another_formats(tmp_path, monkeypatch):
    """Two artifacts at two commits: the follow-up pins the deferred files' artifact."""
    archive = fresh(tmp_path, "two-artifacts")
    files = [
        ("model-00001-of-00001.safetensors", b"st weight bytes", True),
        ("config.json", b"{}", False),
        (SMALL, b"q4 weight bytes", True),
        (BIG, b"q8 weight bytes", True),
        ("tiny-chat-Q6_K.gguf", b"q6 weight bytes", True),
        ("README.md", b"# tiny-chat\n", False),
    ]
    install_recorder(monkeypatch, SizedHub({}, download_error=None, files=files, commit=NEW_COMMIT))
    snapshot = pull(archive, "--include", "*.safetensors", "--include", "config.json", "--yes")
    assert snapshot.exit_code == 0, click.unstyle(snapshot.output)
    install_recorder(monkeypatch, SizedHub({BIG: OVER}, download_error=None, files=files))
    assert pull(archive, "--max-rate", RATE_TEXT, *SELECT).exit_code == 0

    install_recorder(monkeypatch, SizedHub({BIG: OVER}, download_error=None, files=files))
    again = pull(archive, "--max-rate", RATE_TEXT, *SELECT)

    assert again.exit_code == 0, click.unstyle(again.output)
    formats = {a.format: a.revision for a in load_record(model_dir(archive)).artifacts}
    assert formats == {"hf-snapshot": NEW_COMMIT, "gguf": FULL_COMMIT_HASH}, formats
    argv = recovery_argv(last_line_with(again, DEFERRED_LEAD_IN))
    assert revision_of(argv) == FULL_COMMIT_HASH


def model_dir(archive):
    return archive / "models" / "bartowski" / "tiny-chat-GGUF"
