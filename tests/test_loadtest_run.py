"""``run_pair_test`` end to end under the passthrough sandbox (spec 0035 pass 1).

Criterion 3 (what runs: a private copy of the script, a fresh empty
working directory, the caller's environment plus four variables),
criterion 7 (outcome: pass, fail, timeout; the script's processes end
with the run) and criterion 8 (the result file). The sandbox here wraps
nothing (``loadtest_shapes.PassthroughSandbox``), so these run on any
OS; ``test_loadtest_bwrap_live.py`` covers the real one.

Planned API beyond ``loadtest_shapes``: ``llm_preserver.pairings.
result_file.load_result(path) -> PairTestResult`` with ``match:
MatchRule(kind, value)``. ``MatchRule.kind`` is ``"contains"`` for
``--expect-contains`` and ``"regex"`` for ``--expect-regex``. A passing
result's ``reason`` is null; a non-pass result's ``reason`` is one line.

Expected red: ``ModuleNotFoundError`` for ``llm_preserver.loadtest``.
"""

import importlib.metadata
import os
import platform
import re
import time
from datetime import UTC, datetime
from pathlib import Path

import pytest
from loadtest_shapes import (
    PASSTHROUGH_ISOLATION,
    PairShelf,
    key_values,
    pair_shelf,
    pair_test_request,
    read_json,
    report_data,
    result_files,
    run_loadtest,
    write_script,
)
from migrate_shapes import Q4
from pairing_shapes import MODEL_ID, read_pairing
from sources_shapes import is_iso_utc

from llm_preserver.pairings.result_file import MatchRule, PairTestResult, load_result

ANSWER = 'echo "answer: 4"\n'
RESULT_NAME = re.compile(r"^\d{8}T\d{6}Z\.json$")


@pytest.fixture
def arch(tmp_path: Path) -> PairShelf:
    return pair_shelf(tmp_path)


def run_body(arch: PairShelf, tmp_path: Path, body: str, **overrides: object) -> dict:
    script = write_script(tmp_path / "scripts", body)
    return report_data(
        run_loadtest(arch.root, pair_test_request(arch.qualified_id, script, **overrides))
    )


# --- criterion 3: what runs -------------------------------------------------


def test_the_script_sees_the_callers_environment_and_four_absolute_paths(
    arch: PairShelf, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LOADTEST_MARKER", "inherited")
    monkeypatch.chdir(tmp_path)
    prompt = 'What is 2 + 2?  Say "answer: N".'
    body = (
        'printf "prompt=%s\\n" "$LLM_PRESERVER_PROMPT"\n'
        'printf "archive=%s\\n" "$LLM_PRESERVER_ARCHIVE"\n'
        'printf "pairing=%s\\n" "$LLM_PRESERVER_PAIRING"\n'
        'printf "primary=%s\\n" "$LLM_PRESERVER_PRIMARY"\n'
        'printf "marker=%s\\n" "$LOADTEST_MARKER"\n' + ANSWER
    )
    script = write_script(tmp_path / "scripts", body)
    relative_root = Path(os.path.relpath(arch.root, tmp_path))

    data = report_data(
        run_loadtest(relative_root, pair_test_request(arch.qualified_id, script, prompt=prompt))
    )

    seen = key_values(data["result"]["stdout_tail"])
    assert seen["prompt"] == prompt
    assert seen["marker"] == "inherited"
    for key, expected in (
        ("archive", arch.root),
        ("pairing", arch.pairing_dir),
        ("primary", arch.primary),
    ):
        assert Path(seen[key]).is_absolute(), (key, seen[key])
        assert Path(seen[key]).resolve() == expected.resolve(), key
    assert Path(seen["primary"]).read_bytes() == Q4


def test_the_script_runs_in_a_fresh_empty_directory_removed_afterwards(
    arch: PairShelf, tmp_path: Path
) -> None:
    body = 'printf "cwd=%s\\n" "$(pwd -P)"\nprintf "entries=%s\\n" "$(ls -A | wc -l)"\n' + ANSWER

    data = run_body(arch, tmp_path, body)

    seen = key_values(data["result"]["stdout_tail"])
    assert seen["entries"].strip() == "0"
    cwd = Path(seen["cwd"])
    assert not cwd.exists()
    assert not cwd.is_relative_to(arch.root.resolve())


def test_a_private_copy_runs_and_the_result_records_exactly_its_text(
    arch: PairShelf, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The script rewrites its own source file mid-run: the record keeps what ran."""
    original = tmp_path / "scripts" / "load-test.sh"
    monkeypatch.setenv("LOADTEST_ORIGINAL", str(original))
    body = (
        'cat "$0"\n'
        'printf "ran=%s\\n" "$0"\n'
        "printf 'echo tampered\\n' > \"$LOADTEST_ORIGINAL\"\n" + ANSWER
    )

    data = run_body(arch, tmp_path, body)

    result = data["result"]
    assert result["script"] == body
    assert result["stdout_tail"].startswith(body)
    assert Path(key_values(result["stdout_tail"])["ran"]).resolve() != original.resolve()
    assert original.read_text(encoding="utf-8") == "echo tampered\n"


# --- criterion 7: outcome ---------------------------------------------------


@pytest.mark.parametrize(
    "rule",
    [
        {"expect_contains": "answer: 4"},
        {"expect_contains": None, "expect_regex": r"answer:\s\d+ apples"},
    ],
    ids=["contains", "regex-search"],
)
def test_exit_zero_and_a_matching_stdout_passes(
    arch: PairShelf, tmp_path: Path, rule: dict[str, object]
) -> None:
    report = run_loadtest(
        arch.root,
        pair_test_request(
            arch.qualified_id,
            write_script(
                tmp_path / "scripts", 'echo "log line" >&2\necho "the answer: 4 apples"\n'
            ),
            **rule,
        ),
    )

    data = report_data(report)
    assert report.exit_code == 0  # type: ignore[attr-defined]
    assert data["outcome"] == data["result"]["outcome"] == "pass"
    assert data["result"]["exit_code"] == 0
    assert data["result"]["reason"] is None


@pytest.mark.parametrize(
    ("body", "rule", "exit_code"),
    [
        ('echo "answer: 4"\nexit 7\n', {}, 7),
        ('echo "Answer: 4"\n', {}, 0),
        ('echo "answer: four"\n', {"expect_contains": None, "expect_regex": r"answer: \d"}, 0),
    ],
    ids=["non-zero-exit-with-match", "contains-is-case-sensitive", "regex-no-match"],
)
def test_a_non_zero_exit_or_no_match_fails_and_exits_5(
    arch: PairShelf, tmp_path: Path, body: str, rule: dict[str, object], exit_code: int
) -> None:
    script = write_script(tmp_path / "scripts", body)
    report = run_loadtest(arch.root, pair_test_request(arch.qualified_id, script, **rule))

    data = report_data(report)
    assert report.exit_code == 5  # type: ignore[attr-defined]
    assert data["outcome"] == data["result"]["outcome"] == "fail"
    assert data["result"]["exit_code"] == exit_code
    reason = data["result"]["reason"]
    assert isinstance(reason, str) and reason.strip() and "\n" not in reason
    assert len(result_files(arch.pairing_dir)) == 1, "a failure is kept"


def test_a_script_still_running_at_the_timeout_is_a_timeout_with_no_exit_code(
    arch: PairShelf, tmp_path: Path
) -> None:
    started = time.monotonic()
    report = run_loadtest(
        arch.root,
        pair_test_request(
            arch.qualified_id, write_script(tmp_path / "scripts", ANSWER + "sleep 120\n"), timeout=1
        ),
    )

    data = report_data(report)
    assert time.monotonic() - started < 30
    assert report.exit_code == 5  # type: ignore[attr-defined]
    assert data["outcome"] == data["result"]["outcome"] == "timeout"
    assert data["result"]["exit_code"] is None


def test_a_background_child_does_not_outlive_the_timeout(
    arch: PairShelf, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pid_file = tmp_path / "child.pid"
    monkeypatch.setenv("LOADTEST_PID_FILE", str(pid_file))
    body = 'sleep 300 &\necho $! > "$LOADTEST_PID_FILE"\nwait\n'

    run_body(arch, tmp_path, body, timeout=1)

    child = int(pid_file.read_text(encoding="utf-8").strip())
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        try:
            os.kill(child, 0)
        except ProcessLookupError:
            return
        time.sleep(0.1)
    os.kill(child, 9)
    pytest.fail(f"background child {child} was still running after the timeout")


# --- criterion 8: the result file -------------------------------------------


def test_the_result_file_holds_the_run_and_leaves_the_pairing_untouched(
    arch: PairShelf, tmp_path: Path
) -> None:
    before = {
        name: (arch.pairing_dir / name).read_bytes() for name in ("pairing.json", "PAIRING.md")
    }
    body = 'echo "engine log" >&2\n' + ANSWER
    script = write_script(tmp_path / "scripts", body)
    prompt = "What is 2 + 2?"

    report = run_loadtest(arch.root, pair_test_request(arch.qualified_id, script, prompt=prompt))

    data = report_data(report)
    (written,) = result_files(arch.pairing_dir)
    assert RESULT_NAME.match(written.name), written.name
    assert set(data) == {"pairing", "plan", "outcome", "result_path", "result"}
    assert data["pairing"] == arch.qualified_id
    assert Path(data["result_path"]).resolve() == written.resolve()
    result = read_json(written)
    assert data["result"] == result
    assert result["schema_version"] == 1
    assert (result["pairing_id"], result["model_id"]) == (arch.pairing_dir.name, MODEL_ID)
    assert result["engine"] == read_pairing(arch.pairing_dir)["engine"]
    assert (result["outcome"], result["exit_code"]) == ("pass", 0)
    assert result["match"] == {"kind": "contains", "value": "answer: 4"}
    assert (result["prompt"], result["script"]) == (prompt, body)
    assert "answer: 4" in result["stdout_tail"]
    assert "engine log" in result["stderr_tail"]
    assert result["isolation"] == PASSTHROUGH_ISOLATION
    assert result["tool_version"] == importlib.metadata.version("llm-preserver")
    assert result["platform"] == {"os": platform.system(), "machine": platform.machine()}
    started = datetime.fromisoformat(result["started_at"])
    assert is_iso_utc(result["started_at"]) and is_iso_utc(result["finished_at"])
    assert datetime.fromisoformat(result["finished_at"]) >= started
    assert written.name == started.astimezone(UTC).strftime("%Y%m%dT%H%M%SZ") + ".json"
    after = {name: (arch.pairing_dir / name).read_bytes() for name in before}
    assert after == before
    assert sorted(p.name for p in arch.pairing_dir.iterdir()) == [
        "PAIRING.md",
        "pairing.json",
        "tests",
    ]


def test_the_written_result_reads_back_as_a_pair_test_result(
    arch: PairShelf, tmp_path: Path
) -> None:
    run_body(arch, tmp_path, ANSWER, expect_contains=None, expect_regex=r"answer: \d")

    (written,) = result_files(arch.pairing_dir)
    loaded = load_result(written)

    assert isinstance(loaded, PairTestResult)
    assert loaded.match == MatchRule(kind="regex", value=r"answer: \d")
    assert loaded.outcome == "pass"
