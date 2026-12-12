"""``admit`` under a held claim, an interrupt, and a killed run (spec 0036 1, 12).

A concurrent ``admit`` of the same id is refused at exit 3, not
interleaved: the claim is the spec 0025 marker in the id's staging leaf
(``.staging/@NAMESPACE/NAME/.llm-preserver-pull.json``), planted here,
never mocked. Ctrl-C, SIGHUP and SIGTERM during staging exit 130 / 129 /
143 with no version and nothing left in staging (the interrupt is raised
from the late-bound ``llm_preserver.hashing.sha256_of`` seam). A run
killed outright can leave its staging directory; it is never deleted
automatically, and the next ``admit`` names it; a ``--plan`` beside a
running ``admit`` (its claim held by a live pid) never calls that run's
staging directory "killed". An interrupt that lands after the version's
rename never says nothing was admitted.

Expected red (test-first): the next ``admit`` does not name a leftover
staging directory yet (a behavior-level ``AssertionError``). The claim
and interrupt tests pin behavior pass 1 already has. Round 2: the
interrupt message said "the admission was stopped" rather than the
documented "the staging directory was removed and nothing was
admitted"; the dead-holder and other-host staging tests pin behavior
already there (``holder_may_be_running``).
"""

import os
from collections.abc import Callable
from pathlib import Path

import click
import pytest
from pairing_shapes import Shelf
from produced_shapes import (
    COMMAND,
    INPUT_ARG,
    OUTPUT,
    OUTPUT_REL,
    PRODUCED_ID,
    admit,
    admit_request,
    make_output,
    produced_shelf,
    staged_dirs,
    tool_arg,
    version_path,
)
from pull_claim_shapes import (
    DEAD_PID,
    MARKER_NAME,
    OTHER_HOST,
    OTHER_USER_PID,
    THIS_HOST,
    holder,
    install_kill,
    pin_host,
    plant,
)
from sources_shapes import file_policy
from typer.testing import CliRunner, Result

from llm_preserver.cli import app

runner = CliRunner()


@pytest.fixture
def arch(tmp_path: Path) -> Shelf:
    return produced_shelf(tmp_path)


@pytest.fixture
def cli(monkeypatch: pytest.MonkeyPatch, arch: Shelf) -> Callable[..., Result]:
    """``llm-preserver admit`` of one output into ``arch`` under the ``file://`` policy."""
    monkeypatch.delenv("LLM_PRESERVER_ARCHIVE", raising=False)

    def invoke(local: Path, *extra: str) -> Result:
        monkeypatch.setattr("llm_preserver.cli.sources_cmd.URL_POLICY", file_policy())
        argv = [PRODUCED_ID, "--output", f"{local}:{OUTPUT_REL}", "--input", INPUT_ARG]
        argv += ["--tool", tool_arg(arch), "--command", COMMAND, *extra, str(arch.root)]
        return runner.invoke(app, ["admit", *argv])

    return invoke


def leaf(root: Path) -> Path:
    return root / ".staging" / "@acme" / "tiny-chat-q4"


def test_a_concurrent_admit_of_the_same_id_is_refused_at_exit_three(
    arch: Shelf, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from llm_preserver.sources.errors import SourceError

    pin_host(monkeypatch)
    install_kill(monkeypatch)
    claim = leaf(arch.root) / MARKER_NAME
    planted = plant(claim, holder(tmp_path, pid=OTHER_USER_PID, repo_id=PRODUCED_ID))

    with pytest.raises(SourceError) as info:
        admit(arch.root, admit_request(arch, make_output(tmp_path)))

    assert info.value.exit_code == 3
    assert not version_path(arch.root).exists()
    assert claim.read_bytes() == planted  # another run's claim is not this run's to remove


@pytest.mark.parametrize(
    ("make", "code"),
    [("ctrl-c", 130), ("sighup", 129), ("sigterm", 143)],
)
def test_an_interrupt_while_staging_leaves_no_version_and_nothing_staged(
    cli: Callable[..., Result],
    arch: Shelf,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    make: str,
    code: int,
) -> None:
    from llm_preserver import hashing
    from llm_preserver.cli.pull_exec.termination import Terminated

    raised: BaseException = {
        "ctrl-c": KeyboardInterrupt(),
        "sighup": Terminated(1),
        "sigterm": Terminated(15),
    }[make]

    def interrupted(*_args: object, **_kwargs: object) -> str:
        raise raised

    monkeypatch.setattr(hashing, "sha256_of", interrupted)
    local = make_output(tmp_path)

    result = cli(local, "--json")

    out = click.unstyle(result.output)
    assert result.exit_code == code, out
    assert "the staging directory was removed and nothing was admitted" in out, out
    assert "last fetch" not in out, out  # the sources commands' wording, not admit's
    assert not version_path(arch.root).exists()
    assert staged_dirs(arch.root) == []
    assert not (leaf(arch.root) / MARKER_NAME).exists()
    assert local.read_bytes() == OUTPUT


def test_a_leftover_staging_directory_is_never_deleted_and_the_next_admit_names_it(
    cli: Callable[..., Result], arch: Shelf, tmp_path: Path
) -> None:
    leftover = leaf(arch.root) / "admit-4242"
    (leftover / "gguf").mkdir(parents=True)
    (leftover / OUTPUT_REL).write_bytes(b"half-copied bytes of a killed run")

    result = cli(make_output(tmp_path), "--json")

    assert (leftover / OUTPUT_REL).read_bytes() == b"half-copied bytes of a killed run"
    assert "admit-4242" in click.unstyle(result.output), click.unstyle(result.output)


def test_plan_never_calls_a_running_admits_staging_directory_killed(
    cli: Callable[..., Result], arch: Shelf, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pin_host(monkeypatch)
    install_kill(monkeypatch)  # OTHER_USER_PID is alive (another user's process)
    plant(leaf(arch.root) / MARKER_NAME, holder(tmp_path, pid=OTHER_USER_PID, repo_id=PRODUCED_ID))
    live = leaf(arch.root) / f"admit-{OTHER_USER_PID}"
    (live / "gguf").mkdir(parents=True)
    killed = leaf(arch.root) / "admit-4242"  # no claim names it: a killed run's
    killed.mkdir()

    result = cli(make_output(tmp_path), "--plan")

    out = click.unstyle(result.output)
    assert result.exit_code == 0, out
    assert killed.name in out, out  # leftovers are named, so silence below means something
    named = [line for line in out.splitlines() if live.name in line]
    assert all("running" in line for line in named), named  # unnamed, or "may be running"
    assert live.is_dir()


@pytest.mark.parametrize(
    ("host", "named"),
    [(THIS_HOST, True), (OTHER_HOST, False)],
    ids=["dead-pid-this-host", "pid-on-another-host"],
)
def test_a_claim_holders_staging_directory_is_leftover_only_when_provably_gone(
    cli: Callable[..., Result],
    arch: Shelf,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    host: str,
    named: bool,
) -> None:
    # holder_may_be_running: another host's holder may be running (its pid
    # cannot be checked from here); a pid not running on this host is gone.
    pin_host(monkeypatch)
    install_kill(monkeypatch)  # DEAD_PID is reported gone
    plant(
        leaf(arch.root) / MARKER_NAME,
        holder(tmp_path, pid=DEAD_PID, hostname=host, repo_id=PRODUCED_ID),
    )
    staged = leaf(arch.root) / f"admit-{DEAD_PID}"
    (staged / "gguf").mkdir(parents=True)

    result = cli(make_output(tmp_path), "--plan")

    out = click.unstyle(result.output)
    assert result.exit_code == 0, out
    lines = [line for line in out.splitlines() if staged.name in line]
    if named:
        assert any("killed" in line for line in lines), out
    else:
        assert all("running" in line for line in lines), lines  # unnamed, or "may be running"
    assert staged.is_dir()  # never deleted either way


def test_an_interrupt_after_the_version_appeared_never_says_nothing_was_admitted(
    cli: Callable[..., Result], arch: Shelf, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real_rename = os.rename

    def rename_then_interrupt(src: object, dst: object, *args: object, **kwargs: object) -> None:
        real_rename(src, dst, *args, **kwargs)  # type: ignore[arg-type]
        if Path(str(dst)).name == "v1":
            raise KeyboardInterrupt

    monkeypatch.setattr(os, "rename", rename_then_interrupt)

    result = cli(make_output(tmp_path))

    out = click.unstyle(result.output)
    assert result.exit_code == 130, out
    assert (version_path(arch.root) / OUTPUT_REL).read_bytes() == OUTPUT
    assert "nothing was admitted" not in out, out
    assert "admitted" in out, out  # "was admitted" or "may have been admitted"
