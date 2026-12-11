"""``pair test`` match rules that cannot tell an answer from an echo (spec 0035 criterion 2).

An empty ``--expect-contains`` or ``--expect-regex`` matches any output,
and a rule that already matches the prompt text passes on an engine that
echoes the prompt without answering. Both are input problems (exit 2),
collected with every other problem before the sandbox opens.

Expected red: pytest's ``DID NOT RAISE`` (the run passes today), or one
problem where two are due.
"""

from pathlib import Path

import pytest
from loadtest_shapes import (
    PairShelf,
    pair_shelf,
    pair_test_request,
    refused_test,
    report_data,
    run_loadtest,
    write_script,
)

from llm_preserver.pairings.checks import PairingRefusedError

ECHO = 'printf "%s\\n" "$LLM_PRESERVER_PROMPT"\n'
"""A script that answers nothing: it prints the prompt back."""


@pytest.fixture
def arch(tmp_path: Path) -> PairShelf:
    return pair_shelf(tmp_path)


def refusal(root: Path, req: object, *, plan: bool = False) -> PairingRefusedError:
    error: PairingRefusedError = refused_test(root, req, plan=plan)  # type: ignore[assignment]
    return error


@pytest.mark.parametrize("plan", [False, True], ids=["run", "plan"])
@pytest.mark.parametrize(
    ("flag", "overrides"),
    [
        ("--expect-contains", {"expect_contains": ""}),
        ("--expect-regex", {"expect_contains": None, "expect_regex": ""}),
    ],
    ids=["contains", "regex"],
)
def test_an_empty_match_value_is_one_exit_2_problem_naming_its_flag(
    arch: PairShelf, tmp_path: Path, flag: str, overrides: dict[str, object], plan: bool
) -> None:
    script = write_script(tmp_path / "scripts", ECHO)

    error = refusal(arch.root, pair_test_request(arch.qualified_id, script, **overrides), plan=plan)

    (problem,) = error.problems
    assert (problem.code, error.exit_code) == (2, 2)
    assert problem.input == flag
    assert "empty" in problem.detail
    assert problem.detail.strip() and "\n" not in problem.detail


@pytest.mark.parametrize(
    ("flag", "overrides"),
    [
        ("--expect-contains", {"prompt": "Reply with answer: 4 please."}),
        (
            "--expect-contains",
            {"prompt": "Reply as 'answer: 4'.", "expect_contains": "answer: 4"},
        ),
        (
            "--expect-regex",
            {"prompt": "What is 2 + 2? answer: 7", "expect_contains": None, "expect_regex": r"\d"},
        ),
    ],
    ids=["contains-in-prompt", "contains-quoted-in-prompt", "regex-matches-prompt"],
)
def test_a_rule_the_prompt_already_meets_is_refused_because_an_echo_would_pass(
    arch: PairShelf, tmp_path: Path, flag: str, overrides: dict[str, object]
) -> None:
    script = write_script(tmp_path / "scripts", ECHO)

    error = refusal(arch.root, pair_test_request(arch.qualified_id, script, **overrides))

    (problem,) = error.problems
    assert (problem.code, error.exit_code) == (2, 2)
    assert problem.input == flag
    assert "prompt" in problem.detail and "echo" in problem.detail
    assert "\n" not in problem.detail


def test_a_prompt_matching_rule_is_collected_with_the_other_problems(
    arch: PairShelf, tmp_path: Path
) -> None:
    script = write_script(tmp_path / "scripts", ECHO)
    req = pair_test_request(
        arch.qualified_id, script, prompt="say answer: 4", expect_contains="answer: 4", timeout=0
    )

    error = refusal(arch.root, req)

    assert sorted(problem.input for problem in error.problems) == [
        "--expect-contains",
        "--timeout",
    ]
    assert error.exit_code == 2


def test_a_regex_that_does_not_compile_is_reported_once_not_matched_against_the_prompt(
    arch: PairShelf, tmp_path: Path
) -> None:
    script = write_script(tmp_path / "scripts", ECHO)
    req = pair_test_request(
        arch.qualified_id, script, prompt="(", expect_contains=None, expect_regex="("
    )

    (problem,) = refusal(arch.root, req).problems
    assert (problem.input, problem.code) == ("--expect-regex", 2)
    assert "compile" in problem.detail


@pytest.mark.parametrize(
    "overrides",
    [
        {"prompt": "What is 2 + 2?", "expect_contains": "answer: 4"},
        {"prompt": "Reply as 'answer: N'.", "expect_contains": None, "expect_regex": r"answer: \d"},
        {"prompt": "", "expect_contains": "answer: 4"},
    ],
    ids=["contains-not-in-prompt", "regex-not-matching-prompt", "empty-prompt"],
)
def test_a_rule_the_prompt_does_not_meet_runs(
    arch: PairShelf, tmp_path: Path, overrides: dict[str, object]
) -> None:
    script = write_script(tmp_path / "scripts", 'echo "answer: 4"\n')

    report = run_loadtest(arch.root, pair_test_request(arch.qualified_id, script, **overrides))

    assert report_data(report)["outcome"] == "pass"
