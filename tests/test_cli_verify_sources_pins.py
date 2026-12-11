"""``verify`` shows interrupted and partial pins (spec 0031, decision C).

Pass 2 review decision C: ``verify`` lists, as information that never
changes its exit code, each pin ref under ``refs/llm-preserver/pinned/``
that ``sources.json`` does not record (a ``sources pin`` stopped before
it recorded the pin), with ``llm-preserver sources pin <url> <sha>`` as
the fix; and prints one informational line for each recorded pin whose
closure has unresolved links. Neither line appears for a clean archive.

Expected red (test-first): ``verify`` prints neither line today
(behavior-level AssertionError).
"""

from pathlib import Path

import click
import pytest
from git_shapes import Upstream, git, gitmodules, make_upstream
from sources_shapes import add_upstream, new_archive, pin, pin_ref, source_dir
from typer.testing import CliRunner, Result

from llm_preserver.cli import app

runner = CliRunner()

LEGACY_URL = "http://example.test/acme/legacy"  # plain http: never fetched
LEGACY_SHA = "cd" * 20


@pytest.fixture
def archive(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.delenv("LLM_PRESERVER_ARCHIVE", raising=False)
    return new_archive(tmp_path)


def verify(*argv: str) -> Result:
    return runner.invoke(app, ["verify", *argv])


def text(result: Result) -> str:
    return click.unstyle(result.output)


def declared(archive: Path, tmp_path: Path) -> tuple[Upstream, str]:
    upstream = make_upstream(tmp_path)
    add_upstream(archive, upstream.url)
    sha = upstream.tip("main")
    assert sha is not None
    return upstream, sha


def test_an_unrecorded_pin_ref_is_listed_with_the_pin_command_and_exits_zero(
    archive: Path, tmp_path: Path
) -> None:
    # A pin interrupted after its ref was written, before sources.json recorded it.
    upstream, sha = declared(archive, tmp_path)
    git("--git-dir", str(source_dir(archive, upstream)), "update-ref", pin_ref(sha), sha)

    result = verify(str(archive))

    out = text(result)
    assert result.exit_code == 0, out
    (line,) = [entry for entry in out.splitlines() if sha in entry and "sources pin" in entry]
    assert f"llm-preserver sources pin {upstream.url} {sha}" in line


def test_a_recorded_partial_pin_gets_one_informational_line_and_exits_zero(
    archive: Path, tmp_path: Path
) -> None:
    engine = make_upstream(tmp_path, with_history=False)
    e1 = engine.commit(
        files={"README.md": b"engine\n", ".gitmodules": gitmodules({"legacy": LEGACY_URL})},
        gitlinks={"legacy": LEGACY_SHA},
    )
    add_upstream(archive, engine.url)
    assert pin(archive, engine.url, e1).exit_code == 4  # type: ignore[attr-defined]

    result = verify(str(archive))

    out = text(result)
    assert result.exit_code == 0, out
    lines = [entry for entry in out.splitlines() if e1 in entry]
    assert len(lines) == 1, out
    assert "unresolved" in lines[0]
    assert "sources pin" not in out


def test_a_clean_archive_prints_neither_line(archive: Path, tmp_path: Path) -> None:
    upstream, sha = declared(archive, tmp_path)
    assert pin(archive, upstream.url, sha).exit_code == 0  # type: ignore[attr-defined]

    result = verify(str(archive))

    out = text(result)
    assert result.exit_code == 0, out
    assert "sources pin" not in out
    assert "unresolved" not in out
    assert sha not in out
