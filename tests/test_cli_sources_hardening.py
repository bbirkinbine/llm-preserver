"""CLI-level review findings on ``sources`` pass 1 (spec 0031, ADR 0005).

- A relative archive path means the caller's working directory, even
  though git children run from ``/``.
- SIGTERM and SIGHUP unwind like Ctrl-C: git's process group is killed,
  the repo claim is released, and the run exits 143 / 129 with an
  envelope.
- An ``OSError`` the library does not translate still yields exactly
  one envelope, at exit 3 (local environment).

Fixtures follow ``test_cli_sources.py``: the ``URL_POLICY`` seam is
patched at call time to admit ``file://`` upstreams.
"""

import json
import os
import signal
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from git_shapes import fake_git, make_upstream, refs_of
from sources_shapes import add_upstream, file_policy, new_archive, source_dir
from typer.testing import CliRunner, Result

from llm_preserver.cli import app

runner = CliRunner()
CLAIM = ".llm-preserver-pull.json"


@pytest.fixture
def cli(monkeypatch: pytest.MonkeyPatch) -> Callable[..., Result]:
    """``llm-preserver sources <argv>`` under the test ``file://`` policy."""
    monkeypatch.delenv("LLM_PRESERVER_ARCHIVE", raising=False)

    def invoke(*argv: str) -> Result:
        monkeypatch.setattr("llm_preserver.cli.sources_cmd.URL_POLICY", file_policy())
        return runner.invoke(app, ["sources", *argv])

    return invoke


def envelope(result: Result) -> dict[str, object]:
    lines = [line for line in result.stdout.splitlines() if line.strip()]
    assert len(lines) == 1, result.stdout  # exactly one envelope
    loaded: dict[str, object] = json.loads(lines[0])
    return loaded


def test_a_relative_archive_path_is_relative_to_the_callers_directory(
    cli: Callable[..., Result], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    archive = new_archive(tmp_path)
    upstream = make_upstream(tmp_path)
    monkeypatch.chdir(tmp_path)

    added = cli("add", upstream.url, "archive", "--json")
    assert added.exit_code == 0, added.output
    assert refs_of(source_dir(archive, upstream)) == refs_of(upstream.bare)
    assert Path(str(envelope(added)["data"]["path"])).is_absolute()  # type: ignore[index]

    new_tip = upstream.commit()
    synced = cli("sync", "archive", "--json")
    assert synced.exit_code == 0, synced.output
    assert refs_of(source_dir(archive, upstream))["refs/heads/main"] == new_tip

    listed = cli("list", "archive", "--json")
    assert listed.exit_code == 0, listed.output
    (source,) = envelope(listed)["data"]["sources"]  # type: ignore[index]
    assert source["size_bytes"] > 0


class _UnhandledTermination(Exception):
    """Stands in for the default action of SIGTERM/SIGHUP, which kills Python.

    Without it, a run that installs no handler would kill pytest itself;
    with it, such a run surfaces as an uncaught exception instead.
    """


@pytest.fixture
def guarded_signals() -> Iterator[None]:
    def guard(signum: int, frame: object) -> None:
        raise _UnhandledTermination(signum)

    previous = {sig: signal.signal(sig, guard) for sig in (signal.SIGTERM, signal.SIGHUP)}
    yield
    for sig, handler in previous.items():
        signal.signal(sig, handler)


def _signal_when_written(pidfile: Path, signum: int) -> threading.Thread:
    """Send ``signum`` to this process once the fake git writes its pid."""

    def deliver() -> None:
        deadline = time.monotonic() + 10
        while not pidfile.exists() and time.monotonic() < deadline:
            time.sleep(0.02)
        os.kill(os.getpid(), signum)

    thread = threading.Thread(target=deliver, daemon=True)
    thread.start()
    return thread


@pytest.mark.parametrize(("signum", "code"), [(signal.SIGTERM, 143), (signal.SIGHUP, 129)])
@pytest.mark.usefixtures("guarded_signals")
def test_a_termination_signal_kills_git_releases_the_claim_and_exits_with_an_envelope(
    cli: Callable[..., Result],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    signum: int,
    code: int,
) -> None:
    archive = new_archive(tmp_path)
    pidfile = tmp_path / "git.pid"
    fake_git(
        tmp_path / "bin",
        f'case " $* " in *" fetch "*) echo $$ > {pidfile}.tmp; '
        f"/bin/mv {pidfile}.tmp {pidfile}; exec /bin/sleep 30;; esac\nexit 0",
    )
    monkeypatch.setenv("PATH", str(tmp_path / "bin"))
    url = (tmp_path / "upstreams" / "example.test" / "acme" / "engine.git").as_uri()
    thread = _signal_when_written(pidfile, signum)

    started = time.monotonic()
    result = cli("add", url, str(archive), "--json")
    thread.join()

    assert time.monotonic() - started < 10
    assert result.exit_code == code, result.output
    doc = envelope(result)
    assert (doc["ok"], doc["exit_code"], doc["fault_domain"]) == (False, code, "terminated")
    git_pid = int(pidfile.read_text(encoding="utf-8"))
    with pytest.raises(ProcessLookupError):
        os.killpg(git_pid, 0)  # the whole git process group is gone
    repo = archive / "sources" / "example.test" / "acme" / "engine.git"
    assert not (repo / CLAIM).exists()
    assert not (archive / "sources" / CLAIM).exists()


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads a mode-000 directory anyway")
def test_an_unreadable_sources_directory_is_one_envelope_at_exit_three(
    cli: Callable[..., Result], tmp_path: Path
) -> None:
    archive = new_archive(tmp_path)
    add_upstream(archive, make_upstream(tmp_path).url)
    sources = archive / "sources"
    sources.chmod(0o000)
    try:
        result = cli("list", str(archive), "--json")
    finally:
        sources.chmod(0o755)

    assert result.exit_code == 3, result.output
    doc = envelope(result)
    assert (doc["ok"], doc["fault_domain"]) == (False, "local-environment")
    assert str(sources) in str(doc["message"])
