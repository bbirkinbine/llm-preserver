"""``pair test`` under the real bubblewrap sandbox (spec 0035 criteria 4, 5, 7).

Where this skips: the whole module is skipped unless the platform is
Linux, ``bwrap`` is on ``PATH``, and ``bwrap --dev-bind / / --unshare-net
true`` succeeds. macOS dev machines skip it, and so does CI wherever
``bwrap`` is absent or the runner blocks unprivileged user namespaces.
There the sandbox is covered only by the unit tests in
``test_loadtest_sandbox.py`` (the ``bwrap`` argv, the socket masks, the
probe's judge, ``open_sandbox``'s refusals with faked ``which`` and
``run``). These tests run on the owner's Linux GPU host, the live check
owed before the spec is called shipped. A green CI run does not imply
this module ran.

Product imports are lazy (inside each test), so collecting this module
never needs the planned ``llm_preserver.loadtest`` package; the API is
the one ``loadtest_shapes`` and ``test_loadtest_sandbox`` describe.
"""

import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import pytest
from loadtest_shapes import (
    PairShelf,
    pair_shelf,
    pair_test_request,
    report_data,
    result_files,
    write_script,
)


def _bwrap_usable() -> bool:
    if sys.platform != "linux":
        return False
    bwrap = shutil.which("bwrap")
    if bwrap is None:
        return False
    try:
        done = subprocess.run(  # noqa: S603 - argv list
            [bwrap, "--dev-bind", "/", "/", "--unshare-net", "true"],
            capture_output=True,
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return done.returncode == 0


pytestmark = pytest.mark.skipif(
    not _bwrap_usable(),
    reason="needs Linux with bwrap and unprivileged user namespaces (see module docstring)",
)

LOOPBACK_ECHO = """
import socket
server = socket.create_server(("127.0.0.1", 0))
client = socket.create_connection(server.getsockname(), timeout=10)
peer, _ = server.accept()
client.sendall(b"ping")
print(peer.recv(4).decode())
"""

CONNECT = """
import socket, sys
probe = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
try:
    probe.connect(sys.argv[1])
except OSError as exc:
    print("unreachable", exc.errno)
else:
    print("reachable")
"""


@pytest.fixture
def arch(tmp_path: Path) -> PairShelf:
    return pair_shelf(tmp_path)


def in_sandbox(root: Path, command: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
    from llm_preserver.loadtest.sandbox import open_sandbox

    sandbox = open_sandbox(root)
    return subprocess.run(  # noqa: S603 - argv list built by the sandbox
        sandbox.wrap(command, cwd),
        cwd=cwd,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


def run_real(arch: PairShelf, tmp_path: Path, body: str, **overrides: object) -> object:
    from llm_preserver.loadtest.run import run_pair_test

    script = write_script(tmp_path / "scripts", body)
    req = pair_test_request(arch.qualified_id, script, **overrides)
    return run_pair_test(arch.root, req, plan=False)  # type: ignore[arg-type]


def test_the_probe_passes_and_the_sandbox_sees_only_loopback(
    arch: PairShelf, tmp_path: Path
) -> None:
    from llm_preserver.loadtest.sandbox import open_sandbox

    sandbox = open_sandbox(arch.root)
    assert sandbox.isolation["mechanism"] == "bwrap"

    done = in_sandbox(arch.root, ["cat", "/proc/net/dev"], tmp_path)

    assert done.returncode == 0, done.stderr
    names = [line.split(":", 1)[0].strip() for line in done.stdout.splitlines()[2:]]
    assert names == ["lo"]


def test_a_loopback_server_answers_inside_the_sandbox(arch: PairShelf, tmp_path: Path) -> None:
    done = in_sandbox(arch.root, [sys.executable, "-I", "-c", LOOPBACK_ECHO], tmp_path)

    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == "ping"


def test_a_unix_socket_named_by_docker_host_is_unreachable_inside(
    arch: PairShelf, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    short = Path(tempfile.mkdtemp(prefix="lp-", dir="/tmp"))  # short: AF_UNIX path limit
    path = str(short / "docker.sock")
    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        server.bind(path)
        server.listen(1)
        monkeypatch.setenv("DOCKER_HOST", f"unix://{path}")
        outside = subprocess.run(  # noqa: S603 - argv list
            [sys.executable, "-I", "-c", CONNECT, path],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        inside = in_sandbox(arch.root, [sys.executable, "-I", "-c", CONNECT, path], tmp_path)
    finally:
        server.close()
        Path(path).unlink(missing_ok=True)
        short.rmdir()

    assert outside.stdout.strip() == "reachable", "control: the socket answers on the host"
    assert inside.stdout.startswith("unreachable"), (inside.stdout, inside.stderr)


def test_a_setsid_grandchild_does_not_outlive_the_timeout(
    arch: PairShelf, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """PIDs are namespaced, so a sentinel file shows whether it survived."""
    sentinel = tmp_path / "survived"
    monkeypatch.setenv("LOADTEST_SENTINEL", str(sentinel))
    body = (
        "setsid sh -c 'sleep 3; touch \"$LOADTEST_SENTINEL\"' >/dev/null 2>&1 &\n"
        'echo "answer: 4"\nsleep 120\n'
    )

    report = run_real(arch, tmp_path, body, timeout=1)

    assert report_data(report)["outcome"] == "timeout"
    time.sleep(6)
    assert not sentinel.exists(), "the setsid grandchild ran past the timeout"


def test_a_script_that_answers_then_exits_7_is_a_fail_not_a_sandbox_fault(
    arch: PairShelf, tmp_path: Path
) -> None:
    """bwrap sends ``exit-code`` 7, so the script ran; its outcome is recorded."""
    report = run_real(arch, tmp_path, 'echo "answer: 4"\nexit 7\n')

    data = report_data(report)
    assert data["outcome"] == "fail"
    assert data["result"]["exit_code"] == 7
    assert len(result_files(arch.pairing_dir)) == 1


def test_a_passing_script_with_a_background_child_ends_promptly_and_takes_it_down(
    arch: PairShelf, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``sleep 300 &`` holds stdout open; the run must not wait for it.

    PIDs are namespaced, so a sentinel file shows whether a sibling survived.
    """
    sentinel = tmp_path / "survived"
    monkeypatch.setenv("LOADTEST_SENTINEL", str(sentinel))
    body = (
        "sleep 300 &\n"
        "sh -c 'sleep 3; touch \"$LOADTEST_SENTINEL\"' >/dev/null 2>&1 &\n"
        'echo "answer: 4"\nexit 0\n'
    )

    began = time.monotonic()
    report = run_real(arch, tmp_path, body, timeout=120)
    elapsed = time.monotonic() - began

    assert report_data(report)["outcome"] == "pass"
    assert elapsed < 60, f"the run waited {elapsed:.0f}s for a background child"
    time.sleep(6)
    assert not sentinel.exists(), "a background child outlived the passing run"


def test_a_full_run_passes_and_records_the_bwrap_isolation(arch: PairShelf, tmp_path: Path) -> None:
    report = run_real(arch, tmp_path, 'echo "answer: 4"\n')

    data = report_data(report)
    assert report.exit_code == 0  # type: ignore[attr-defined]
    assert data["outcome"] == "pass"
    (written,) = result_files(arch.pairing_dir)
    assert data["result"]["isolation"]["mechanism"] == "bwrap"
    assert data["result"]["isolation"]["version"]
    assert written.is_file()


def test_the_script_cannot_write_into_the_archive(arch: PairShelf, tmp_path: Path) -> None:
    body = (
        'if touch "$LLM_PRESERVER_ARCHIVE/planted" 2>/dev/null; then echo wrote;'
        " else echo archive-read-only; fi\n"
    )

    report = run_real(arch, tmp_path, body, expect_contains="archive-read-only")

    assert report_data(report)["outcome"] == "pass"
    assert not (arch.root / "planted").exists()
    assert len(result_files(arch.pairing_dir)) == 1, "the tool writes the result outside"


def test_a_symlinked_archive_root_plans_and_runs(arch: PairShelf, tmp_path: Path) -> None:
    """``bwrap --ro-bind LINK LINK`` fails on a symlink; the realpath is bound instead."""
    from llm_preserver.loadtest.run import run_pair_test

    link = tmp_path / "archive-link"
    link.symlink_to(arch.root, target_is_directory=True)
    script = write_script(tmp_path / "scripts", 'echo "answer: 4"\n')
    req = pair_test_request(arch.qualified_id, script)

    planned = run_pair_test(link, req, plan=True)  # type: ignore[arg-type]
    ran = run_pair_test(link, req, plan=False)  # type: ignore[arg-type]

    assert planned.exit_code == 0
    assert (ran.exit_code, report_data(ran)["outcome"]) == (0, "pass")
    assert len(result_files(arch.pairing_dir)) == 1


def test_a_sandbox_that_cannot_start_exits_3_and_records_nothing(
    arch: PairShelf, tmp_path: Path
) -> None:
    """A mask whose mount point cannot be made stops bwrap before the script runs.

    The mount point is under the host ``/proc`` (still the host's when
    the masks apply; the sandbox's own ``/proc`` comes later), where no
    user, root included, can create a directory. bwrap 0.11.1 still sends
    its ``child-pid`` status line (written before the mounts) but never
    an ``exit-code`` line, which is what the run reads (criterion 4).
    """
    import dataclasses

    from llm_preserver.loadtest.masks import Mask
    from llm_preserver.loadtest.run import run_pair_test
    from llm_preserver.loadtest.sandbox import open_sandbox
    from llm_preserver.sources.errors import SourceEnvError

    def broken(root: Path) -> object:
        sandbox = open_sandbox(root)
        unmakeable = Mask(path="/proc/llm-preserver-no-such-mask", kind="dir")
        return dataclasses.replace(sandbox, masks=(*sandbox.masks, unmakeable))

    script = write_script(tmp_path / "scripts", 'echo "answer: 4"\n')
    req = pair_test_request(arch.qualified_id, script)

    with pytest.raises(SourceEnvError) as info:
        run_pair_test(arch.root, req, opener=broken)  # type: ignore[arg-type]

    assert info.value.exit_code == 3
    assert str(info.value).startswith("the sandbox did not start: "), str(info.value)
    assert result_files(arch.pairing_dir) == []
