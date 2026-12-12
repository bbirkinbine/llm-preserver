"""``pull`` refuses produced ids (spec 0036 criterion 19).

An ``@NAMESPACE/NAME`` id names a produced artifact, which only
``admit`` brings into the archive: ``pull`` refuses it at exit 2 before
any hub call (the hub-client seam, ``llm_preserver.cli.HubClient``, is
faked here and records every method called on it), saying the id is a
produced artifact and naming ``admit``.

Output is ``click.unstyle``d; nothing here counts lines.

Expected red (test-first): ``pull`` hands the id to the hub client,
which rejects it as an invalid repo id (behavior-level AssertionError
on the recorded calls and the message).
"""

from pathlib import Path

import click
import pytest
from typer.testing import CliRunner

from llm_preserver.cli import app

runner = CliRunner()


class RecordingHub:
    """A hub-client double that records every method called and answers none."""

    def __init__(self) -> None:
        self.calls: list[str] = []

    def __getattr__(self, name: str) -> object:
        def record(*args: object, **kwargs: object) -> None:
            self.calls.append(name)
            raise AssertionError(f"hub method {name} called for a produced id")

        return record


@pytest.mark.parametrize("argv", [[], ["--plan"], ["--whole-repo"]], ids=["plain", "plan", "whole"])
def test_pull_refuses_a_produced_id_before_any_hub_call_and_names_admit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, argv: list[str]
) -> None:
    import llm_preserver.cli as cli_module
    from llm_preserver.archive import init_archive

    monkeypatch.delenv("LLM_PRESERVER_ARCHIVE", raising=False)
    hub = RecordingHub()
    monkeypatch.setattr(cli_module, "HubClient", lambda *args, **kwargs: hub)
    root = tmp_path / "archive"
    init_archive(root)

    result = runner.invoke(app, ["pull", "@acme/x", str(root), "--yes", *argv])
    out = click.unstyle(result.output)

    assert result.exit_code == 2, out
    assert hub.calls == []
    assert "produced" in out
    assert "admit" in out
