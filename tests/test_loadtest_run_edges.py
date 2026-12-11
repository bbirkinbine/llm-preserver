"""``run_pair_test`` edge routes (spec 0035 criteria 4, 7, 10; review fixes).

A symlinked archive root reaches the sandbox resolved: ``bwrap
--ro-bind LINK LINK`` fails when LINK is a symlink, so the opener (and
the bind it builds) gets the realpath. A script that exits 0 leaving a
background child does not leave the child running (criterion 7, "by
any route"). An ``OSError`` while starting the run (the temporary
directory, or ``Popen``) is an exit-3 fault that says the test could
not start, not that the archive cannot be used.

These run under the passthrough sandbox, on any OS;
``test_loadtest_bwrap_live.py`` repeats the symlink case under ``bwrap``.
"""

import os
import time
from pathlib import Path

import pytest
from loadtest_shapes import (
    PairShelf,
    PassthroughSandbox,
    RecordingOpener,
    pair_shelf,
    pair_test_request,
    report_data,
    result_files,
    run_loadtest,
    write_script,
)

from llm_preserver.sources.errors import SourceEnvError

ANSWER = 'echo "answer: 4"\n'
SCRATCH = "/nonexistent/scratch/llm-preserver-script-x"


@pytest.fixture
def arch(tmp_path: Path) -> PairShelf:
    return pair_shelf(tmp_path)


@pytest.mark.parametrize("plan", [False, True], ids=["run", "plan"])
def test_a_symlinked_archive_root_reaches_the_sandbox_resolved(
    arch: PairShelf, tmp_path: Path, plan: bool
) -> None:
    link = tmp_path / "archive-link"
    link.symlink_to(arch.root, target_is_directory=True)
    opener = RecordingOpener()
    script = write_script(tmp_path / "scripts", ANSWER)

    report = run_loadtest(
        link, pair_test_request(arch.qualified_id, script), plan=plan, opener=opener
    )

    assert report.exit_code == 0  # type: ignore[attr-defined]
    assert opener.calls == [arch.root.resolve()]
    assert not opener.calls[0].is_symlink()


def test_a_passing_script_that_leaves_a_background_child_does_not_leave_it_running(
    arch: PairShelf, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pid_file = tmp_path / "child.pid"
    monkeypatch.setenv("LOADTEST_PID_FILE", str(pid_file))
    body = 'sleep 300 &\necho $! > "$LOADTEST_PID_FILE"\n' + ANSWER + "exit 0\n"
    script = write_script(tmp_path / "scripts", body)

    report = run_loadtest(arch.root, pair_test_request(arch.qualified_id, script))

    assert report_data(report)["outcome"] == "pass"
    child = int(pid_file.read_text(encoding="utf-8").strip())
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        try:
            os.kill(child, 0)
        except ProcessLookupError:
            return
        time.sleep(0.1)
    os.kill(child, 9)
    pytest.fail(f"background child {child} of a passing script was still running")


class _MissingExecutableSandbox(PassthroughSandbox):
    """Wraps the command in an executable that does not exist, so ``Popen`` fails."""

    def wrap(self, command: list[str], cwd: Path) -> list[str]:
        """Prefix ``command`` with a missing program."""
        return ["/nonexistent/llm-preserver-test/bwrap", *command]


def _no_temporary_directory(*_args: object, **_kwargs: object) -> object:
    raise PermissionError(13, "Permission denied", SCRATCH)


@pytest.mark.parametrize("where", ["popen", "tempdir"])
def test_an_os_error_starting_the_run_is_an_exit_3_cannot_start_fault(
    arch: PairShelf, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, where: str
) -> None:
    script = write_script(tmp_path / "scripts", ANSWER)
    if where == "popen":
        opener: object = lambda _root: _MissingExecutableSandbox()  # noqa: E731
        cause = "/nonexistent/llm-preserver-test/bwrap"
    else:
        monkeypatch.setattr(
            "llm_preserver.loadtest.run.tempfile.TemporaryDirectory", _no_temporary_directory
        )
        opener = RecordingOpener()
        cause = f"Permission denied: {SCRATCH}"

    with pytest.raises(SourceEnvError) as info:
        run_loadtest(arch.root, pair_test_request(arch.qualified_id, script), opener=opener)

    message = str(info.value)
    assert info.value.exit_code == 3
    assert message.startswith("cannot start the test: "), message
    assert cause in message, message
    assert "archive" not in message, message
    assert result_files(arch.pairing_dir) == []
