"""``pair test`` input checks, all reported at once (spec 0035 criterion 6).

Like ``pair add``, every input problem of one run is collected into one
``PairingRefusedError`` (``Problem(code, input, detail)``, exit 2): the
pairing (missing or unreadable), the script (unreadable, empty, over
1 MiB, not UTF-8), exactly one ``--expect-*``, a regex that compiles,
``--timeout`` > 0, a prompt of at most 64 KiB, and a secret-scan hit in
the script or the prompt (named by input and line, never by value).
The sandbox opens only when no input problem was found, so one run
never mixes 2 and 3. The paired model files (exit 5) and the faults
that stop a run at once (exit 1) are in
``test_loadtest_archive_checks.py``.

Expected red: behavior ``AssertionError`` (or pytest's ``DID NOT
RAISE``) for the pass-2 checks: timeout, prompt size, secrets. The
pairing, script and ``--expect-*`` checks pass on pass 1.
"""

import contextlib
import json
import os
import shutil
import threading
from pathlib import Path

import pytest
from loadtest_shapes import (
    PairShelf,
    pair_shelf,
    pair_test_request,
    refused_test,
    report_data,
    result_files,
    run_loadtest,
    write_script,
)
from pairing_shapes import MODEL_ID
from secret_shapes import leaked, tokens

from llm_preserver.pairings.checks import PairingRefusedError

TOKENS = tokens()
ANSWER = 'echo "answer: 4"\n'
MAX_PROMPT = 64 * 1024
MAX_SCRIPT = 1024 * 1024


@pytest.fixture
def arch(tmp_path: Path) -> PairShelf:
    return pair_shelf(tmp_path)


def refusal(root: Path, req: object, *, plan: bool = False) -> PairingRefusedError:
    error: PairingRefusedError = refused_test(root, req, plan=plan)  # type: ignore[assignment]
    return error


def shown(error: PairingRefusedError) -> str:
    """Everything a refusal shows: its message and every problem."""
    return f"{error} {error!r} " + json.dumps([p.to_dict() for p in error.problems])


def named_once(error: PairingRefusedError, name: str) -> bool:
    return sum(name in problem.input for problem in error.problems) == 1


# --- input problems: exit 2 ---------------------------------------------------


@pytest.mark.parametrize("plan", [False, True], ids=["run", "plan"])
def test_every_input_problem_is_reported_once_in_one_refusal(
    arch: PairShelf, tmp_path: Path, plan: bool
) -> None:
    script_secret, prompt_secret = TOKENS["hf"], TOKENS["github-classic"]
    script = write_script(tmp_path / "scripts", f"set -e\nexport HF_TOKEN={script_secret}\n")
    req = pair_test_request(
        f"{MODEL_ID}/no-such-pairing",
        script,
        prompt=f"Say hi.\nkey {prompt_secret}\n",
        expect_contains=None,
        expect_regex="(unclosed",
        timeout=0,
    )

    error = refusal(arch.root, req, plan=plan)

    assert error.exit_code == 2
    assert [problem.code for problem in error.problems] == [2] * 5, error.problems
    for name in ("no-such-pairing", str(script), "--prompt", "--expect-regex", "--timeout"):
        assert named_once(error, name), f"{name} not named exactly once: {error.problems}"
    assert leaked(shown(error), script_secret) == []
    assert leaked(shown(error), prompt_secret) == []
    assert result_files(arch.pairing_dir) == []


def _missing_pairing(arch: PairShelf, tmp_path: Path) -> tuple[dict, str]:
    return {"pairing": f"{MODEL_ID}/no-such-pairing"}, "no-such-pairing"


def _unreadable_pairing(arch: PairShelf, tmp_path: Path) -> tuple[dict, str]:
    (arch.pairing_dir / "pairing.json").write_text("{not json", encoding="utf-8")
    return {}, arch.qualified_id


def _script(content: bytes | None) -> object:
    def build(arch: PairShelf, tmp_path: Path) -> tuple[dict, str]:
        path = tmp_path / "scripts" / "given.sh"
        if content is not None:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
        return {"script": path}, str(path)

    return build


def _flags(name: str, **overrides: object) -> object:
    def build(arch: PairShelf, tmp_path: Path) -> tuple[dict, str]:
        return dict(overrides), name

    return build


@pytest.mark.parametrize(
    "build",
    [
        _missing_pairing,
        _unreadable_pairing,
        _script(None),
        _script(b""),
        _script(b"#" * (MAX_SCRIPT + 1)),
        _script(b'echo "answer: 4"\n\xff\xfe\n'),
        _flags("--expect", expect_contains=None, expect_regex=None),
        _flags("--expect", expect_contains="answer: 4", expect_regex="answer"),
        _flags("--expect-regex", expect_contains=None, expect_regex="answer: [4"),
        _flags("--timeout", timeout=0),
        _flags("--timeout", timeout=-5),
        _flags("--prompt", prompt="a" * (MAX_PROMPT + 1)),
    ],
    ids=[
        "missing-pairing",
        "unreadable-pairing",
        "script-unreadable",
        "script-empty",
        "script-over-1MiB",
        "script-not-utf8",
        "no-expect",
        "two-expects",
        "regex-does-not-compile",
        "timeout-zero",
        "timeout-negative",
        "prompt-over-64KiB",
    ],
)
def test_each_input_problem_alone_is_one_exit_2_problem_naming_its_input(
    arch: PairShelf, tmp_path: Path, build: object
) -> None:
    overrides, name = build(arch, tmp_path)  # type: ignore[operator]
    script = overrides.pop("script", None) or write_script(tmp_path / "scripts", ANSWER)

    error = refusal(arch.root, pair_test_request(arch.qualified_id, script, **overrides))

    (problem,) = error.problems
    assert (problem.code, error.exit_code) == (2, 2)
    assert name in problem.input, problem
    assert problem.detail.strip() and "\n" not in problem.detail


@pytest.mark.parametrize("where", ["script", "prompt"])
def test_a_secret_in_the_script_or_prompt_names_input_and_line_never_the_value(
    arch: PairShelf, tmp_path: Path, where: str
) -> None:
    value = TOKENS["openai-project"]
    secret_text = f"# notes\nexport PATH=/opt/engine/bin:$PATH\nexport OPENAI_API_KEY={value}\n"
    if where == "script":
        script = write_script(tmp_path / "scripts", secret_text + ANSWER)
        req = pair_test_request(arch.qualified_id, script)
        name = str(script)
    else:
        script = write_script(tmp_path / "scripts", ANSWER)
        req = pair_test_request(arch.qualified_id, script, prompt=secret_text)
        name = "--prompt"

    error = refusal(arch.root, req)

    (problem,) = error.problems
    assert (problem.code, error.exit_code) == (2, 2)
    assert name in problem.input
    assert "line 3" in f"{problem.input} {problem.detail}"
    assert leaked(shown(error), value) == []
    assert "pairing can never be edited" not in problem.detail, "pair add's remedy, not this one"


@pytest.mark.parametrize(
    "overrides",
    [
        {"prompt": ""},
        {"prompt": "a" * MAX_PROMPT},
        {"timeout": 1},
        {"body": ANSWER + "#" * (MAX_SCRIPT - len(ANSWER) - 1) + "\n"},
    ],
    ids=["empty-prompt", "prompt-of-64KiB", "timeout-one-second", "script-of-1MiB"],
)
def test_inputs_at_their_limits_are_accepted_and_run(
    arch: PairShelf, tmp_path: Path, overrides: dict[str, object]
) -> None:
    body = str(overrides.pop("body", ANSWER))
    script = write_script(tmp_path / "scripts", body)

    report = run_loadtest(arch.root, pair_test_request(arch.qualified_id, script, **overrides))

    assert report_data(report)["outcome"] == "pass"
    assert len(result_files(arch.pairing_dir)) == 1


def test_a_pairing_id_beginning_with_a_dot_is_refused_as_an_id_problem(
    arch: PairShelf, tmp_path: Path
) -> None:
    """A crashed ``pair add``'s ``.tmp-<pid>`` holds a whole pairing; it is not one."""
    hidden = arch.pairing_dir.parent / ".tmp-999"
    shutil.copytree(arch.pairing_dir, hidden)
    script = write_script(tmp_path / "scripts", ANSWER)

    error = refusal(arch.root, pair_test_request(f"{MODEL_ID}/.tmp-999", script))

    (problem,) = error.problems
    assert (problem.code, error.exit_code) == (2, 2)
    assert ".tmp-999" in problem.input
    assert "OWNER/REPO/PAIRING_ID" in problem.detail
    assert result_files(hidden) == []


def test_a_script_that_reports_no_size_is_still_capped_at_1_MiB(
    arch: PairShelf, tmp_path: Path
) -> None:
    """A FIFO (or ``/dev/stdin``) stats as 0 bytes; the cap counts what is read."""
    fifo = tmp_path / "script.fifo"
    os.mkfifo(fifo)

    def feed() -> None:
        with contextlib.suppress(OSError), fifo.open("wb") as pipe:
            pipe.write(b"#" * (MAX_SCRIPT + 1) + b"\n" + ANSWER.encode())

    writer = threading.Thread(target=feed, daemon=True)
    writer.start()

    error = refusal(arch.root, pair_test_request(arch.qualified_id, fifo))
    writer.join(10)

    (problem,) = error.problems
    assert (problem.code, error.exit_code) == (2, 2)
    assert str(fifo) in problem.input
    assert str(MAX_SCRIPT) in problem.detail
