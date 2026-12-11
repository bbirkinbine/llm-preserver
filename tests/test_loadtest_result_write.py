"""``pair test`` output limits, ``--plan`` and failure paths (spec 0035 criteria 7-10).

Criterion 8: a same-second result gets ``-2``, ``-3`` names, never
overwriting; each tail keeps the last 64 KiB of its stream with secret
lines redacted (the rule itself is pinned in
``test_loadtest_redact.py``). Criterion 7: stdout is matched in full up
to 16 MiB, past that the outcome is ``fail`` with reason ``output too
large``. Criterion 9: ``--plan`` runs the checks and the sandbox probe,
then writes nothing and runs no script. Criterion 10: ``plan`` is
filled on every run; a result that cannot be written exits 3 with the
result still in the envelope; Ctrl-C ends the script's processes,
writes no result and exits 130.

Expected red: behavior ``AssertionError`` (tails not redacted, no
overflow outcome, write failure loses the result), and the store's
current ``SourceEnvError`` refusing a taken same-second name.
"""

import hashlib
import json
import os
import subprocess
import time
from pathlib import Path

import click
import pytest
from loadtest_shapes import (
    PASSTHROUGH_ISOLATION,
    PairShelf,
    RecordingOpener,
    fake_opener,
    pair_shelf,
    pair_test_request,
    report_data,
    result_files,
    run_loadtest,
    write_script,
)
from secret_shapes import PRIV, leaked, pem_block, tokens
from typer.testing import CliRunner

from llm_preserver.cli import app
from llm_preserver.loadtest.store import write_result
from llm_preserver.pairings.result_file import load_result

ANSWER = 'echo "answer: 4"\n'
TAIL = 64 * 1024
MAX_STDOUT = 16 * 1024 * 1024
SEAM = "llm_preserver.loadtest.sandbox.open_sandbox"


@pytest.fixture
def arch(tmp_path: Path) -> PairShelf:
    return pair_shelf(tmp_path)


def run_body(arch: PairShelf, tmp_path: Path, body: str, **overrides: object) -> object:
    script = write_script(tmp_path / "scripts", body)
    return run_loadtest(arch.root, pair_test_request(arch.qualified_id, script, **overrides))


def cli_argv(arch: PairShelf, script: Path) -> list[str]:
    return [
        "pair", "test", arch.qualified_id, "--script", str(script), "--prompt", "2 + 2?",
        "--expect-contains", "answer: 4", "--json", str(arch.root),
    ]  # fmt: skip


# --- criterion 8: names, tails --------------------------------------------------


def test_results_started_in_the_same_second_are_named_dash_2_and_dash_3(
    arch: PairShelf, tmp_path: Path
) -> None:
    run_body(arch, tmp_path, ANSWER)
    (first,) = result_files(arch.pairing_dir)
    original = first.read_bytes()
    result = load_result(first)

    second = write_result(arch.pairing_dir, result)
    third = write_result(arch.pairing_dir, result)

    assert (second.name, third.name) == (f"{first.stem}-2.json", f"{first.stem}-3.json")
    assert first.read_bytes() == original
    assert load_result(second) == load_result(third) == result
    assert result_files(arch.pairing_dir) == sorted([first, second, third])


def test_a_temp_file_another_host_is_writing_is_left_alone(arch: PairShelf, tmp_path: Path) -> None:
    """PIDs repeat across hosts sharing one archive: a same-PID temp is not ours."""
    run_body(arch, tmp_path, ANSWER)
    (first,) = result_files(arch.pairing_dir)
    theirs = arch.pairing_dir / "tests" / f".tmp-{os.getpid()}"
    theirs.write_bytes(b"another host's half-written result")

    second = write_result(arch.pairing_dir, load_result(first))

    assert theirs.read_bytes() == b"another host's half-written result"
    assert load_result(second) == load_result(first)
    probe = os.open(tmp_path / "mode-probe", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
    os.close(probe)
    expected_mode = (tmp_path / "mode-probe").stat().st_mode & 0o777
    assert second.stat().st_mode & 0o777 == expected_mode, "readable like a claimed name"
    leftovers = {p.name for p in (arch.pairing_dir / "tests").iterdir()} - {
        first.name,
        second.name,
        theirs.name,
    }
    assert leftovers == set(), "the writer's own temp file is gone"


def test_each_tail_keeps_the_last_64_KiB_of_its_stream(arch: PairShelf, tmp_path: Path) -> None:
    filler = "head -c 300000 /dev/zero | tr '\\0' x"
    body = (
        f"echo FIRST-OUT\n{filler}\necho\necho LAST-OUT\n"
        f"echo FIRST-ERR >&2\n{filler} >&2\necho >&2\necho LAST-ERR >&2\n" + ANSWER
    )

    result = report_data(run_body(arch, tmp_path, body))["result"]

    for tail, first, last in (
        (result["stdout_tail"], "FIRST-OUT", "LAST-OUT\nanswer: 4\n"),
        (result["stderr_tail"], "FIRST-ERR", "LAST-ERR\n"),
    ):
        assert len(tail.encode("utf-8")) == TAIL
        assert tail.endswith(last)
        assert first not in tail


def test_secret_lines_in_both_tails_are_redacted_and_the_rest_kept(
    arch: PairShelf, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The secrets come from files, so the script text itself passes the scan."""
    token, block = tokens()["hf"], pem_block(PRIV)
    logs = tmp_path / "logs"
    logs.mkdir()
    (logs / "out").write_text(f"before-out\n{block}\nafter-out\n", encoding="utf-8")
    (logs / "err").write_text(f"before-err\nhub token {token}\nafter-err\n", encoding="utf-8")
    monkeypatch.setenv("LOADTEST_LOGS", str(logs))
    body = 'cat "$LOADTEST_LOGS/out"\ncat "$LOADTEST_LOGS/err" >&2\n' + ANSWER

    report = run_body(arch, tmp_path, body)

    data = report_data(report)
    assert data["outcome"] == "pass", "stdout is matched before redaction, in full"
    (written,) = result_files(arch.pairing_dir)
    text = written.read_text(encoding="utf-8")
    assert leaked(text, token) == []
    for body_line in block.splitlines()[1:-1]:
        assert leaked(text, body_line) == []
    out, err = data["result"]["stdout_tail"], data["result"]["stderr_tail"]
    assert out.startswith("before-out\n") and out.endswith("after-out\nanswer: 4\n")
    assert err.startswith("before-err\n") and err.endswith("after-err\n")
    assert "redacted" in out.lower() and "redacted" in err.lower()


# --- criterion 7: the 16 MiB stdout limit ---------------------------------------


@pytest.mark.parametrize(
    ("extra", "outcome"), [(0, "pass"), (1, "fail")], ids=["exactly-16MiB", "one-byte-over"]
)
def test_stdout_is_matched_in_full_up_to_16_MiB_and_fails_past_it(
    arch: PairShelf, tmp_path: Path, extra: int, outcome: str
) -> None:
    filler = MAX_STDOUT - len("answer: 4\n") + extra
    body = f"echo 'answer: 4'\nhead -c {filler} /dev/zero | tr '\\0' x\n"

    report = run_body(arch, tmp_path, body)

    result = report_data(report)["result"]
    assert (result["outcome"], result["exit_code"]) == (outcome, 0)
    if outcome == "fail":
        assert result["reason"] == "output too large"
        assert report.exit_code == 5  # type: ignore[attr-defined]


# --- criteria 9, 10: --plan and the plan fields ---------------------------------


def test_plan_runs_the_probe_then_writes_nothing_and_runs_no_script(
    arch: PairShelf, tmp_path: Path
) -> None:
    sentinel = tmp_path / "ran"
    script = write_script(tmp_path / "scripts", f'touch "{sentinel}"\n' + ANSWER)
    opener = RecordingOpener()
    before = sorted(p.name for p in arch.pairing_dir.iterdir())

    report = run_loadtest(
        arch.root, pair_test_request(arch.qualified_id, script), plan=True, opener=opener
    )

    data = report_data(report)
    assert report.exit_code == 0  # type: ignore[attr-defined]
    assert (data["outcome"], data["result_path"], data["result"]) == (None, None, None)
    assert opener.calls == [arch.root]
    assert not sentinel.exists()
    assert sorted(p.name for p in arch.pairing_dir.iterdir()) == before


@pytest.mark.parametrize("plan", [True, False], ids=["plan", "run"])
def test_the_plan_says_what_runs_on_every_run(arch: PairShelf, tmp_path: Path, plan: bool) -> None:
    body = "# load test\n" + ANSWER
    script = write_script(tmp_path / "scripts", body)
    req = pair_test_request(
        arch.qualified_id, script, expect_contains=None, expect_regex=r"answer: \d", timeout=90
    )

    data = report_data(run_loadtest(arch.root, req, plan=plan))

    assert data["plan"] == {
        "pairing": arch.qualified_id,
        "script_bytes": len(body.encode("utf-8")),
        "script_sha256": hashlib.sha256(body.encode("utf-8")).hexdigest(),
        "match": {"kind": "regex", "value": r"answer: \d"},
        "timeout": 90,
        "isolation": PASSTHROUGH_ISOLATION,
    }


# --- criterion 10: write failure, Ctrl-C ----------------------------------------


def test_a_result_that_cannot_be_written_exits_3_and_the_envelope_keeps_it(
    arch: PairShelf, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tests = arch.pairing_dir / "tests"
    tests.write_text("", encoding="utf-8")  # a file where the directory goes
    monkeypatch.setattr(SEAM, fake_opener)
    script = write_script(tmp_path / "scripts", ANSWER)

    result = CliRunner().invoke(app, cli_argv(arch, script))

    assert result.exit_code == 3, result.output
    doc = json.loads(result.stdout)
    assert doc["fault_domain"] == "local-environment"
    assert str(tests) in click.unstyle(doc["message"])
    data = doc["data"] or {}
    assert data.get("outcome") == "pass"
    assert (data.get("result") or {}).get("script") == ANSWER
    assert tests.is_file() and tests.read_text(encoding="utf-8") == ""


class _InterruptedPopen(subprocess.Popen):  # type: ignore[type-arg]
    """Ctrl-C while ``run_script`` waits, once the script has started its child."""

    pid_file: Path

    def wait(self, timeout: float | None = None) -> int:
        if timeout is not None and str(self.args[-1]).endswith(".sh"):  # type: ignore[index]
            deadline = time.monotonic() + 15
            while not self.pid_file.exists() and time.monotonic() < deadline:
                time.sleep(0.05)
            raise KeyboardInterrupt
        return super().wait(timeout)


def test_ctrl_c_ends_the_scripts_processes_writes_no_result_and_exits_130(
    arch: PairShelf, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pid_file, where = tmp_path / "child.pid", tmp_path / "where"
    monkeypatch.setenv("LOADTEST_PID_FILE", str(pid_file))
    monkeypatch.setenv("LOADTEST_WHERE", str(where))
    body = (
        'printf "%s\\n%s\\n" "$(dirname "$0")" "$(pwd -P)" > "$LOADTEST_WHERE"\n'
        'sleep 300 &\necho $! > "$LOADTEST_PID_FILE.tmp"\n'
        'mv "$LOADTEST_PID_FILE.tmp" "$LOADTEST_PID_FILE"\nwait\n'
    )
    script = write_script(tmp_path / "scripts", body)
    monkeypatch.setattr(_InterruptedPopen, "pid_file", pid_file, raising=False)
    monkeypatch.setattr(subprocess, "Popen", _InterruptedPopen)
    monkeypatch.setattr(SEAM, fake_opener)

    result = CliRunner().invoke(app, cli_argv(arch, script))

    assert result.exit_code == 130, result.output
    assert result_files(arch.pairing_dir) == []
    for leftover in where.read_text(encoding="utf-8").splitlines():
        assert not Path(leftover).exists(), f"{leftover} outlived the run"
    child = int(pid_file.read_text(encoding="utf-8").strip())
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        try:
            os.kill(child, 0)
        except ProcessLookupError:
            return
        time.sleep(0.1)
    os.kill(child, 9)
    pytest.fail(f"the script's child {child} was still running after Ctrl-C")
