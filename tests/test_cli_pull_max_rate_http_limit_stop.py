"""Spec 0028 criterion 11: the transfer-time stop, kept for sizes the hub does not declare.

A file the hub lists with no size passes the planning refusal (there is
nothing to compare), and the client then refuses it at transfer time,
having learned its size from the endpoint's HEAD. The pull still exits
2 with no traceback, and prints two commands as the last two lines: the
one that pulls just that file uncapped (``http_limit_shapes``), then the
capped resume command for the rest. Files staged before the stop can be
lost to the queued staging bug (a pull clears its whole staging leaf),
so the paste-and-converge test asserts only that the refused file is
fetched once and the pull completes, never that nothing is refetched.

The last test drives the *declared* path through the same real client:
planning refuses before any GET, so pasting the two commands in order
fetches every file exactly once.

These tests drive the REAL ``HubClient`` offline (``hf_offline_shapes``
style, a multi-file endpoint): the refusal is the installed client's own
``ValueError``, mapped by ``run_capped``, so the tests pin only what the
CLI prints, never the exception type that carries the path. The limit is
patched down to 50 bytes so the bodies stay tiny; the throttle runs on a
``SteppingClock``, so no real time passes. Uncapped, the file is
fetchable (in production, over Xet); the recovery runs lift the
shrunken limit to stand in for that path.
"""

import glob
import hashlib
import shlex

import click
import httpx
import pytest
from hf_offline_shapes import COMMIT, install_offline_hub
from hf_offline_shapes import REPO_ID as PROBE_REPO
from http_limit_shapes import assert_uncapped_recovery, pasted_args, recovery_argv
from huggingface_hub import constants as hf_constants
from max_rate_cli_shapes import ENV_NAME, RESUME, clear_env, command_of
from progress_cli_shapes import new_archive, reset_cli_logging, runner
from throttle_shapes import SteppingClock

import llm_preserver.hub as hub
from llm_preserver.cli import app
from llm_preserver.hub import RepoFile, RepoInfo

LIMIT = 50
CAP = "100K"
BIG = "weights/big.gguf"
ODD = "weights/model[1].gguf"


def three_files(big=BIG):
    return {
        "weights/a.gguf": b"a" * 10,
        big: b"b" * (LIMIT + 50),
        "weights/c.gguf": b"c" * 10,
        # Outside ``weights/*``: keeps the every-weight confirmation out of the way.
        "other/unselected.gguf": b"u" * 10,
    }


class MultiFileEndpoint:
    """Serve HEAD and GET for several files at ``COMMIT``; refuse anything else."""

    def __init__(self, files):
        self.files = files
        self.gets: list[str] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        prefix = f"/{PROBE_REPO}/resolve/{COMMIT}/"
        path = request.url.path.removeprefix(prefix)
        if not request.url.path.startswith(prefix) or path not in self.files:
            return httpx.Response(404, headers={"X-Error-Code": "EntryNotFound"})
        body = self.files[path]
        headers = {
            hf_constants.HUGGINGFACE_HEADER_X_REPO_COMMIT: COMMIT,
            "ETag": f'"{hashlib.sha256(body).hexdigest()}"',
            hf_constants.HUGGINGFACE_HEADER_X_LINKED_SIZE: str(len(body)),
        }
        if request.method == "HEAD":
            return httpx.Response(200, headers=headers)
        self.gets.append(path)
        return httpx.Response(200, headers=headers, content=body)


@pytest.fixture(autouse=True)
def _no_inherited_cap(monkeypatch):
    clear_env(monkeypatch)


def install_probe(monkeypatch, files, undeclared=(BIG, ODD)):
    """The real client, metadata canned in hub order, throttle on a stepping clock.

    Paths in ``undeclared`` are listed with no size; the endpoint's HEAD
    still declares their real size, so the client can refuse them.
    """
    import llm_preserver.cli as cli_module

    class Probe(hub.HubClient):
        def repo_info(self, repo_id, revision=None):
            return RepoInfo(
                commit=COMMIT,
                files=[
                    RepoFile(
                        path=p,
                        size=None if p in undeclared else len(b),
                        sha256=hashlib.sha256(b).hexdigest(),
                    )
                    for p, b in files.items()
                ],
                base_model=None,
                pipeline_tag="text-generation",
                license="apache-2.0",
            )

    clock = SteppingClock()
    monkeypatch.setattr(
        cli_module,
        "HubClient",
        lambda *a, **kw: Probe(*a, clock=clock.now, sleep=clock.sleep, **kw),
    )


def probe_pull(argv):
    reset_cli_logging()
    return runner.invoke(app, argv)


def capped_argv(archive, *extra):
    return ["pull", PROBE_REPO, str(archive), "--include", "weights/*", "--yes", *extra]


def run_stop(tmp_path, monkeypatch, *extra, big=BIG):
    files = three_files(big)
    endpoint = MultiFileEndpoint(files)
    install_probe(monkeypatch, files)
    archive = new_archive(tmp_path)
    with install_offline_hub(tmp_path, monkeypatch, endpoint):
        monkeypatch.setattr(hf_constants, "MAX_HTTP_DOWNLOAD_SIZE", LIMIT)
        result = probe_pull(capped_argv(archive, *extra))
    return archive, result


def last_two(result):
    out = click.unstyle(result.output)
    assert result.exit_code == 2, out
    assert "Traceback" not in out
    lines = out.rstrip().splitlines()
    assert len(lines) >= 2, out
    return lines[-2], lines[-1]


def rate_value(argv):
    assert "--max-rate" in argv, argv
    return argv[argv.index("--max-rate") + 1]


def test_the_stop_prints_the_uncapped_recovery_then_the_capped_resume_as_the_final_line(
    tmp_path, monkeypatch
):
    archive, result = run_stop(tmp_path, monkeypatch, "--max-rate", CAP)

    recovery, final = last_two(result)
    argv = recovery_argv(recovery)
    assert argv is not None, click.unstyle(result.output)
    assert_uncapped_recovery(argv, repo_id=PROBE_REPO, archive=archive, hub_path=BIG)
    assert final.startswith(f"{RESUME}: "), final
    assert rate_value(command_of(final)) == CAP


def test_an_env_supplied_cap_keeps_the_env_u_prefix_and_the_resume_keeps_the_cap(
    tmp_path, monkeypatch
):
    monkeypatch.setenv(ENV_NAME, CAP)

    archive, result = run_stop(tmp_path, monkeypatch)

    recovery, final = last_two(result)
    argv = recovery_argv(recovery)
    assert argv is not None, click.unstyle(result.output)
    assert_uncapped_recovery(argv, repo_id=PROBE_REPO, archive=archive, hub_path=BIG)
    assert final.startswith(f"{RESUME}: "), final
    assert rate_value(command_of(final)) == CAP


def test_a_revision_pinned_capped_pull_pins_the_recovery_command(tmp_path, monkeypatch):
    archive, result = run_stop(tmp_path, monkeypatch, "--max-rate", CAP, "--revision", COMMIT)

    recovery, final = last_two(result)
    argv = recovery_argv(recovery)
    assert argv is not None, click.unstyle(result.output)
    assert_uncapped_recovery(
        argv, repo_id=PROBE_REPO, archive=archive, hub_path=BIG, revision=COMMIT
    )
    assert final.startswith(f"{RESUME}: "), final


def test_a_glob_metacharacter_in_the_refused_name_is_escaped_in_the_recovery(tmp_path, monkeypatch):
    archive, result = run_stop(tmp_path, monkeypatch, "--max-rate", CAP, big=ODD)

    recovery, _final = last_two(result)
    assert shlex.quote(glob.escape(ODD)) in recovery  # 'weights/model[[]1].gguf'
    argv = recovery_argv(recovery)
    assert argv is not None, click.unstyle(result.output)
    assert_uncapped_recovery(argv, repo_id=PROBE_REPO, archive=archive, hub_path=ODD)


def test_the_undeclared_file_reaches_the_client_and_is_never_fetched(tmp_path, monkeypatch):
    """The stop is the client's refusal: a GET for the file never goes out."""
    files = three_files()
    endpoint = MultiFileEndpoint(files)
    install_probe(monkeypatch, files)
    archive = new_archive(tmp_path)
    with install_offline_hub(tmp_path, monkeypatch, endpoint):
        monkeypatch.setattr(hf_constants, "MAX_HTTP_DOWNLOAD_SIZE", LIMIT)
        result = probe_pull(capped_argv(archive, "--max-rate", CAP))

    last_two(result)
    assert "weights/a.gguf" in endpoint.gets  # planning let the pull through
    assert BIG not in endpoint.gets


def paste(argv, monkeypatch):
    """Run a printed recovery as ``env -u`` would: the variable removed first."""
    monkeypatch.delenv(ENV_NAME, raising=False)
    return probe_pull(pasted_args(argv))


def test_pasting_the_recovery_then_the_resume_completes_the_pull(tmp_path, monkeypatch):
    """Undeclared path: the refused file is fetched once, and the archive completes.

    Earlier staged files may be fetched again (the queued staging bug);
    this test deliberately does not assert otherwise.
    """
    files = three_files()
    endpoint = MultiFileEndpoint(files)
    install_probe(monkeypatch, files)
    archive = new_archive(tmp_path)
    with install_offline_hub(tmp_path, monkeypatch, endpoint):
        monkeypatch.setattr(hf_constants, "MAX_HTTP_DOWNLOAD_SIZE", LIMIT)
        stopped = probe_pull(capped_argv(archive, "--max-rate", CAP))
        recovery, final = last_two(stopped)
        recovery_cmd = recovery_argv(recovery)
        assert recovery_cmd is not None, click.unstyle(stopped.output)

        monkeypatch.setattr(hf_constants, "MAX_HTTP_DOWNLOAD_SIZE", 10**12)
        recovered = paste(recovery_cmd, monkeypatch)
        assert recovered.exit_code == 0, click.unstyle(recovered.output)

        monkeypatch.setattr(hf_constants, "MAX_HTTP_DOWNLOAD_SIZE", LIMIT)
        resumed = probe_pull([*command_of(final)[1:], "--yes"])

    assert resumed.exit_code == 0, click.unstyle(resumed.output)
    assert endpoint.gets.count(BIG) == 1  # archived by the recovery, skipped by the resume
    archived = {p.name for p in (archive / "models").rglob("*.gguf")}
    assert archived == {"a.gguf", "big.gguf", "c.gguf"}


def test_a_declared_refusal_pasted_in_order_fetches_every_file_exactly_once(tmp_path, monkeypatch):
    """Declared path: planning refuses before any GET, so nothing is lost or refetched."""
    files = three_files()
    endpoint = MultiFileEndpoint(files)
    install_probe(monkeypatch, files, undeclared=())
    archive = new_archive(tmp_path)
    with install_offline_hub(tmp_path, monkeypatch, endpoint):
        monkeypatch.setattr(hf_constants, "MAX_HTTP_DOWNLOAD_SIZE", LIMIT)
        stopped = probe_pull(capped_argv(archive, "--max-rate", CAP))
        recovery, final = last_two(stopped)
        assert endpoint.gets == []  # refused at planning
        recovery_cmd = recovery_argv(recovery)
        assert recovery_cmd is not None, click.unstyle(stopped.output)

        monkeypatch.setattr(hf_constants, "MAX_HTTP_DOWNLOAD_SIZE", 10**12)
        recovered = paste(recovery_cmd, monkeypatch)
        assert recovered.exit_code == 0, click.unstyle(recovered.output)

        monkeypatch.setattr(hf_constants, "MAX_HTTP_DOWNLOAD_SIZE", LIMIT)
        resumed = probe_pull([*command_of(final)[1:], "--yes"])

    assert resumed.exit_code == 0, click.unstyle(resumed.output)
    assert sorted(endpoint.gets) == ["weights/a.gguf", BIG, "weights/c.gguf"]
    archived = {p.name for p in (archive / "models").rglob("*.gguf")}
    assert archived == {"a.gguf", "big.gguf", "c.gguf"}
