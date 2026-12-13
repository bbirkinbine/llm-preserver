"""CLI wiring for ``pair test`` (spec 0035 criteria 1 and 10, pass 1).

The rules are pinned at the library level (``test_loadtest_*.py``);
these tests check only the wiring of ``llm-preserver pair test
OWNER/REPO/PAIRING_ID --script FILE --prompt TEXT (--expect-contains TEXT
| --expect-regex PATTERN) [--timeout SECONDS] [--plan] [--json]
[ARCHIVE]``: one ADR 0005 envelope (schema ``llm-preserver.pair.test/1``,
``data`` ``{pairing, plan, outcome, result_path, result}``), the same
exit code with and without ``--json``, and the sandbox opener's
refusal as exit 3. Spec 0037 adds the ``@NAMESPACE/NAME/PAIRING_ID``
form for a pairing filed under a produced id: one run, then ``pair
list`` shows it ``proven`` (rules in ``test_loadtest_produced.py``).

The sandbox seam is ``llm_preserver.loadtest.sandbox.open_sandbox``,
read at call time (``opener=None``); every test patches it, to the
passthrough opener or to one that refuses. Output is ``click.unstyle``d
before substring asserts.

Expected red: ``ModuleNotFoundError`` for ``llm_preserver.loadtest``
when the seam is patched.
"""

import json
from collections.abc import Callable
from pathlib import Path

import click
import pytest
from loadtest_shapes import (
    PairShelf,
    fake_opener,
    pair_shelf,
    produced_pair_shelf,
    result_files,
    write_script,
)
from produced_shapes import PRODUCED_ID
from typer.testing import CliRunner, Result

from llm_preserver.cli import app
from llm_preserver.sources.errors import SourceEnvError

SEAM = "llm_preserver.loadtest.sandbox.open_sandbox"
SCHEMA = "llm-preserver.pair.test/1"
PASSING = 'echo "answer: 4"\n'
FAILING = 'echo "answer: 5"\n'

runner = CliRunner()


@pytest.fixture
def cli(monkeypatch: pytest.MonkeyPatch) -> Callable[..., Result]:
    """``llm-preserver pair test <argv>`` under the passthrough sandbox."""
    monkeypatch.delenv("LLM_PRESERVER_ARCHIVE", raising=False)

    def invoke(
        *argv: str, env: dict[str, str] | None = None, opener: object = fake_opener
    ) -> Result:
        monkeypatch.setattr(SEAM, opener)
        return runner.invoke(app, ["pair", "test", *argv], env=env)

    return invoke


@pytest.fixture
def arch(tmp_path: Path) -> PairShelf:
    return pair_shelf(tmp_path)


def argv_for(arch: PairShelf, script: Path, *extra: str) -> list[str]:
    return [
        arch.qualified_id,
        "--script",
        str(script),
        "--prompt",
        "What is 2 + 2?",
        "--expect-contains",
        "answer: 4",
        "--timeout",
        "60",
        *extra,
    ]


def envelope(result: Result) -> dict:
    loaded: dict = json.loads(result.stdout)
    return loaded


def test_pair_test_json_is_one_envelope_with_the_planned_data(
    cli: Callable[..., Result], arch: PairShelf, tmp_path: Path
) -> None:
    script = write_script(tmp_path / "scripts", PASSING)

    result = cli(*argv_for(arch, script, "--json", str(arch.root)))

    assert result.exit_code == 0, result.output
    doc = envelope(result)
    assert doc["schema"] == SCHEMA
    assert (doc["ok"], doc["exit_code"], doc["fault_domain"]) == (True, 0, "success")
    data = doc["data"]
    assert set(data) == {"pairing", "plan", "outcome", "result_path", "result"}
    assert (data["pairing"], data["outcome"]) == (arch.qualified_id, "pass")
    (written,) = result_files(arch.pairing_dir)
    assert Path(data["result_path"]).resolve() == written.resolve()
    assert data["result"] == json.loads(written.read_text(encoding="utf-8"))


@pytest.mark.parametrize("as_json", [False, True], ids=["text", "json"])
@pytest.mark.parametrize(
    ("body", "outcome", "code"), [(PASSING, "pass", 0), (FAILING, "fail", 5)], ids=["pass", "fail"]
)
def test_pair_test_exits_by_outcome_the_same_with_and_without_json(
    cli: Callable[..., Result],
    arch: PairShelf,
    tmp_path: Path,
    body: str,
    outcome: str,
    code: int,
    as_json: bool,
) -> None:
    script = write_script(tmp_path / "scripts", body)
    extra = ["--json"] if as_json else []

    result = cli(*argv_for(arch, script, *extra, str(arch.root)))

    assert result.exit_code == code, result.output
    assert len(result_files(arch.pairing_dir)) == 1
    if as_json:
        assert envelope(result)["data"]["outcome"] == outcome
    else:
        assert outcome in click.unstyle(result.output)


def test_pair_test_of_a_produced_pairing_by_its_at_id_makes_pair_list_show_it_proven(
    cli: Callable[..., Result], tmp_path: Path
) -> None:
    """Spec 0037 criterion 6: ``pair test @NAMESPACE/NAME/PAIRING_ID`` is wired end to end."""
    produced = produced_pair_shelf(tmp_path)
    script = write_script(tmp_path / "scripts", PASSING)

    result = cli(*argv_for(produced, script, "--json", str(produced.root)))

    assert result.exit_code == 0, click.unstyle(result.output)
    assert envelope(result)["data"]["pairing"] == produced.qualified_id
    listed = runner.invoke(app, ["pair", "list", PRODUCED_ID, str(produced.root), "--json"])
    assert listed.exit_code == 0, click.unstyle(listed.output)
    (entry,) = envelope(listed)["data"]["pairings"]
    assert (entry["id"], entry["state"]) == (produced.pairing_dir.name, "proven")


def test_pair_test_reads_the_archive_from_the_environment(
    cli: Callable[..., Result], arch: PairShelf, tmp_path: Path
) -> None:
    script = write_script(tmp_path / "scripts", PASSING)

    result = cli(*argv_for(arch, script, "--json"), env={"LLM_PRESERVER_ARCHIVE": str(arch.root)})

    assert result.exit_code == 0, result.output
    assert envelope(result)["data"]["outcome"] == "pass"


@pytest.mark.parametrize("as_json", [False, True], ids=["text", "json"])
def test_a_sandbox_that_cannot_open_exits_3_and_runs_nothing(
    cli: Callable[..., Result],
    arch: PairShelf,
    tmp_path: Path,
    as_json: bool,
) -> None:
    sentinel = tmp_path / "ran"
    script = write_script(tmp_path / "scripts", f'touch "{sentinel}"\n' + PASSING)

    def refuse(root: Path) -> object:
        raise SourceEnvError("bwrap is not installed; install bubblewrap to run pair test")

    extra = ["--json"] if as_json else []

    result = cli(*argv_for(arch, script, *extra, str(arch.root)), opener=refuse)

    assert result.exit_code == 3, result.output
    assert "bwrap is not installed" in click.unstyle(result.output)
    if as_json:
        assert envelope(result)["fault_domain"] == "local-environment"
    assert not sentinel.exists()
    assert result_files(arch.pairing_dir) == []


@pytest.mark.parametrize(
    ("raised", "code", "opening"),
    [(KeyboardInterrupt(), 130, "interrupted"), (None, 143, "stopped by SIGTERM")],
    ids=["ctrl-c", "sigterm"],
)
def test_an_interrupted_test_says_no_result_was_written_not_a_fetch(
    cli: Callable[..., Result],
    arch: PairShelf,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    raised: BaseException | None,
    code: int,
    opening: str,
) -> None:
    """Criterion 10: the interrupt message speaks of the test, not of ``sources``' fetches.

    The interrupt here lands before any script ran (as during the checks,
    the probe, or ``--plan``), so the message claims no script processes.
    """
    from llm_preserver.cli.pull_exec.termination import Terminated

    exc = raised if raised is not None else Terminated(15)

    def interrupted(*_args: object, **_kwargs: object) -> object:
        raise exc

    monkeypatch.setattr("llm_preserver.cli.pair_cmd.loadtest.run_pair_test", interrupted)
    script = write_script(tmp_path / "scripts", PASSING)

    result = cli(*argv_for(arch, script), str(arch.shelf.root), "--json")

    assert result.exit_code == code
    message = json.loads(result.stdout)["message"]
    assert message.startswith(opening)
    assert "fetch" not in message
    assert "no result was written" in message
    assert "script's processes were ended" not in message, "no script ran"
