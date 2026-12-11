"""A sandbox that fails to start is told from a script that failed (spec 0035 criterion 4).

The real run, and the probe before it, pass ``bwrap --json-status-fd FD``
a pipe. bwrap writes a ``child-pid`` JSON line and an ``exit-code`` line
when the child exits (bwrap.xml, retrieved 2026-12-11, pinned in
``sandbox.py``). Checked with bwrap 0.11.1 on a Linux host
(2026-12-11): the ``child-pid`` line is written before the mounts are
made, so it comes even when setup then fails, and the tool reads none
of it; the ``exit-code`` line comes only when the command ran (exit 0,
exit 7, or killed by a signal alike). A run that ended on its own with
no ``exit-code`` line never started the script: the run exits 3 ("the
sandbox did not start: <stderr tail>") and writes no result, rather
than recording the script as failed. A timed-out run is judged
``timeout`` as before. A probe with no ``exit-code`` line refuses
``open_sandbox`` at exit 3 the same way, so ``--plan`` checks it too
(criterion 9).

API: ``llm_preserver.loadtest.status_fd.parse_status(text) ->
StartStatus(exit_code)``; ``bwrap_argv(..., status_fd=N)``; a sandbox's
``reports_start`` flag, and ``wrap(command, cwd, status_fd=N)`` when it
is set; ``open_sandbox``'s ``run`` seam is called with
``pass_fds=(N,)`` for the probe, N also named after
``--json-status-fd`` in its argv. The test-only
:class:`~loadtest_shapes.PassthroughSandbox` reports no start status and
runs as before.
"""

import json
import os
import subprocess
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import pytest
from loadtest_shapes import (
    PairShelf,
    PassthroughSandbox,
    pair_shelf,
    pair_test_request,
    report_data,
    result_files,
    run_loadtest,
    write_script,
)

from llm_preserver.loadtest.sandbox import BwrapSandbox, bwrap_argv, open_sandbox
from llm_preserver.loadtest.status_fd import parse_status
from llm_preserver.sources.errors import SourceEnvError

ANSWER = 'echo "answer: 4"\n'


@pytest.fixture
def arch(tmp_path: Path) -> PairShelf:
    return pair_shelf(tmp_path)


# --- parsing the status lines ------------------------------------------------


def test_the_exit_code_line_is_read_and_the_child_pid_line_is_ignored() -> None:
    text = (
        json.dumps({"child-pid": 4242, "cgroup-namespace": 1, "net-namespace": 2})
        + "\n"
        + json.dumps({"exit-code": 7})
        + "\n"
    )

    assert parse_status(text).exit_code == 7


@pytest.mark.parametrize(
    "text",
    [
        "",
        "\n",
        json.dumps({"child-pid": 4242}) + "\n",
        json.dumps({"exit-code": "7"}) + "\n",
        json.dumps({"exit-code": True}) + "\n",
        json.dumps({"exit-code": None}) + "\n",
        "not json\n",
        "[1, 2]\n",
        '{"exit-code": 7',
    ],
    ids=[
        "empty",
        "blank",
        "pid-only",
        "code-text",
        "code-bool",
        "code-null",
        "garbage",
        "array",
        "truncated",
    ],
)
def test_no_well_formed_exit_code_line_means_the_command_never_ran(text: str) -> None:
    assert parse_status(text).exit_code is None


def test_unknown_objects_and_members_around_the_exit_code_are_ignored() -> None:
    text = "\n".join(
        [
            json.dumps({"future-thing": {"a": 1}}),
            "garbage",
            json.dumps({"child-pid": 9, "new-member": "x"}),
            json.dumps({"exit-code": 0, "more": []}),
        ]
    )

    assert parse_status(text).exit_code == 0


# --- the bwrap command line ---------------------------------------------------


def test_bwrap_argv_asks_for_the_status_fd_before_the_command() -> None:
    argv = bwrap_argv(
        ["bash", "s.sh"], cwd="/w", archive="/a", masks=[], bwrap="bwrap", status_fd=7
    )

    at = argv.index("--json-status-fd")
    assert argv[at + 1] == "7"
    assert at < argv.index("--") and argv[argv.index("--") + 1 :] == ["bash", "s.sh"]


def test_bwrap_argv_without_a_status_fd_asks_for_none() -> None:
    argv = bwrap_argv(["bash"], cwd="/w", archive="/a", masks=[], bwrap="bwrap")

    assert "--json-status-fd" not in argv


def test_the_bwrap_sandbox_reports_start_and_wraps_with_the_fd() -> None:
    sandbox = BwrapSandbox(bwrap="bwrap", version="0.11.1", archive=Path("/a"), masks=())

    argv = sandbox.wrap(["bash"], Path("/w"), status_fd=9)

    assert sandbox.reports_start is True
    assert argv[argv.index("--json-status-fd") + 1] == "9"
    assert PassthroughSandbox().reports_start is False


# --- the run path -------------------------------------------------------------


@dataclass
class _StatusSandbox(PassthroughSandbox):
    """Reports start status the way bwrap 0.11.1 does.

    ``child-pid`` is written first; then, with ``starts`` false, it
    stands for a bwrap whose setup failed (a mount it could not make):
    it says so on stderr and exits 1 with no ``exit-code`` line.
    Otherwise it runs the command and writes ``exit-code``.
    """

    reports_start: bool = True
    status_line: str | None = None
    starts: bool = True

    def wrap(self, command: list[str], cwd: Path, status_fd: int | None = None) -> list[str]:
        """Write the status line to ``status_fd`` (or fail to start), then run ``command``."""
        assert status_fd is not None, "a sandbox that reports start is given a status fd"
        self.wrapped.append((list(command), Path(cwd)))
        head = ""
        if self.status_line is not None:
            line = self.status_line.replace("'", "'\\''")
            head = f"printf '%s\\n' '{line}' >&{status_fd}; "
        if not self.starts:
            failing = 'echo "bwrap: Can\'t mkdir /no/such/mask: Permission denied" >&2; exit 1'
            return ["bash", "-c", head + failing]
        tail = f'"$@"; rc=$?; printf \'{{"exit-code": %d}}\\n\' "$rc" >&{status_fd}; exit "$rc"'
        return ["bash", "-c", head + tail, "bash", *command]


@pytest.mark.parametrize(
    "status_line",
    [None, json.dumps({"child-pid": 31337, "mnt-namespace": 1})],
    ids=["no-line", "child-pid-then-setup-failed"],
)
def test_a_sandbox_that_never_ran_the_script_exits_3_and_writes_no_result(
    arch: PairShelf, tmp_path: Path, status_line: str | None
) -> None:
    script = write_script(tmp_path / "scripts", ANSWER)
    sandbox = _StatusSandbox(status_line=status_line, starts=False)

    with pytest.raises(SourceEnvError) as info:
        run_loadtest(
            arch.root, pair_test_request(arch.qualified_id, script), opener=lambda _r: sandbox
        )

    message = str(info.value)
    assert info.value.exit_code == 3
    assert message.startswith("the sandbox did not start: "), message
    assert "Can't mkdir /no/such/mask" in message, message
    assert "\n" not in message
    assert result_files(arch.pairing_dir) == []


@pytest.mark.parametrize(
    ("body", "outcome"),
    [(ANSWER, "pass"), ('echo "answer: 4"\nexit 1\n', "fail")],
    ids=["script-passes", "script-exits-1"],
)
def test_a_sandbox_that_reports_its_child_records_the_script_outcome(
    arch: PairShelf, tmp_path: Path, body: str, outcome: str
) -> None:
    script = write_script(tmp_path / "scripts", body)
    sandbox = _StatusSandbox(status_line=json.dumps({"child-pid": 31337}))

    report = run_loadtest(
        arch.root, pair_test_request(arch.qualified_id, script), opener=lambda _r: sandbox
    )

    assert report_data(report)["outcome"] == outcome
    assert len(result_files(arch.pairing_dir)) == 1


def test_a_timed_out_run_is_a_timeout_not_a_sandbox_fault(arch: PairShelf, tmp_path: Path) -> None:
    """Killed at the timeout, bwrap writes no ``exit-code``; the run is still judged."""
    script = write_script(tmp_path / "scripts", "sleep 30\n")
    sandbox = _StatusSandbox(status_line=json.dumps({"child-pid": 31337}))
    request = pair_test_request(arch.qualified_id, script, timeout=1)

    report = run_loadtest(arch.root, request, opener=lambda _r: sandbox)

    assert report_data(report)["outcome"] == "timeout"
    assert len(result_files(arch.pairing_dir)) == 1


# --- the probe reads the same channel -------------------------------------------


class _ProbeRun:
    """Stands in for ``subprocess.run``: ``--version``, then a probe that sees only ``lo``.

    The probe writes bwrap's ``child-pid`` line to the status fd named in
    its argv, and an ``exit-code`` line only when ``exit_line`` is set
    (bwrap 0.11.1 sends ``child-pid`` even when setup then fails).
    """

    def __init__(self, *, exit_line: bool) -> None:
        self.exit_line = exit_line
        self.pass_fds: list[object] = []

    def __call__(self, argv: Sequence[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        argv = list(argv)
        if argv[1:] == ["--version"]:
            return subprocess.CompletedProcess(argv, 0, "bubblewrap 0.11.1\n", "")
        self.pass_fds.append(kwargs.get("pass_fds"))
        assert "--json-status-fd" in argv, "the probe must ask bwrap for its status lines"
        fd = int(argv[argv.index("--json-status-fd") + 1])
        lines = [{"child-pid": 31337}] + ([{"exit-code": 0}] if self.exit_line else [])
        os.write(fd, "".join(json.dumps(line) + "\n" for line in lines).encode())
        report = json.dumps({"interfaces": ["lo"], "reachable": []}) + "\n"
        return subprocess.CompletedProcess(argv, 0, report, "")


def _open(run: _ProbeRun) -> object:
    return open_sandbox(
        Path("/srv/archive"), system="linux", which=lambda _n: "/usr/bin/bwrap", run=run
    )  # type: ignore[arg-type]


def test_a_probe_with_no_exit_code_status_refuses_the_sandbox_at_exit_3() -> None:
    run = _ProbeRun(exit_line=False)

    with pytest.raises(SourceEnvError) as info:
        _open(run)

    message = str(info.value)
    assert info.value.exit_code == 3
    assert message.startswith("the bwrap sandbox did not start"), message
    assert "exit-code" in message, message


def test_a_probe_that_reports_its_exit_code_opens_the_sandbox() -> None:
    run = _ProbeRun(exit_line=True)

    sandbox = _open(run)

    assert dict(sandbox.isolation)["mechanism"] == "bwrap"  # type: ignore[attr-defined]
    (fds,) = run.pass_fds
    assert isinstance(fds, tuple) and len(fds) == 1, fds
