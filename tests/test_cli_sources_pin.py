"""CLI wiring for ``sources pin <url> <sha> [ARCHIVE]`` (spec 0031 3, 5, 9b).

The rules (full-SHA only, unfetched and undeclared refusals, idempotent
re-pin, submodule closure) are pinned in ``test_sources_pin.py`` and
``test_sources_submodules.py``. These tests check only that the command
emits them through the ADR 0005 envelope (schema
``llm-preserver.sources.pin/1``; ``data`` is ``{url, sha, pinned:[{url,
sha, created}], unfetchable:[{path, url, sha, reason}], complete,
plan}``), agrees with its human text, and exits the same with and
without ``--json``: 0 for a complete closure, 4 for a partial one. The
held-claim case is the ``pin`` row of
``test_cli_sources.py::test_a_held_repo_claim_exits_three_naming_the_activity``.

Expected red (test-first): no ``sources pin`` command yet (Click usage
error, exit 2; a behavior-level AssertionError on the exit code).
"""

import json
from collections.abc import Callable
from pathlib import Path

import click
import pytest
from git_shapes import gitmodules, make_upstream, refs_of
from sources_shapes import add_upstream, file_policy, new_archive, pin_ref, source_dir
from typer.testing import CliRunner, Result

from llm_preserver.cli import app

runner = CliRunner()


@pytest.fixture
def cli(monkeypatch: pytest.MonkeyPatch) -> Callable[..., Result]:
    """``llm-preserver sources <argv>``, seam patched at call time (see test_cli_sources)."""
    monkeypatch.delenv("LLM_PRESERVER_ARCHIVE", raising=False)

    def invoke(*argv: str) -> Result:
        monkeypatch.setattr("llm_preserver.cli.sources_cmd.URL_POLICY", file_policy())
        return runner.invoke(app, ["sources", *argv])

    return invoke


@pytest.fixture
def archive(tmp_path: Path) -> Path:
    return new_archive(tmp_path)


def envelope(result: Result) -> dict:
    loaded: dict = json.loads(result.stdout)
    return loaded


def test_pin_json_is_one_envelope_and_the_human_text_carries_its_message(
    cli: Callable[..., Result], archive: Path, tmp_path: Path
) -> None:
    upstream = make_upstream(tmp_path)
    add_upstream(archive, upstream.url)
    sha = upstream.tip("main")
    assert sha is not None

    as_json = cli("pin", upstream.url, sha.upper(), str(archive), "--json")
    # Both re-pins are the same idempotent no-op, so their messages match.
    again_text = cli("pin", upstream.url, sha, str(archive))
    again_json = cli("pin", upstream.url, sha, str(archive), "--json")

    assert as_json.exit_code == again_text.exit_code == again_json.exit_code == 0, as_json.output
    doc = envelope(as_json)
    assert doc["schema"] == "llm-preserver.sources.pin/1"
    assert (doc["ok"], doc["exit_code"], doc["fault_domain"]) == (True, 0, "success")
    data = doc["data"]
    assert set(data) >= {"url", "sha", "pinned", "unfetchable", "complete", "plan"}
    assert (data["url"], data["sha"], data["complete"], data["plan"]) == (
        upstream.url,
        sha,
        True,
        False,
    )
    assert data["pinned"] == [{"url": upstream.url, "sha": sha, "created": True}]
    assert data["unfetchable"] == []
    assert refs_of(source_dir(archive, upstream))[pin_ref(sha)] == sha
    for line in as_json.stderr.splitlines():
        if line.strip():
            assert isinstance(json.loads(line), dict)
    assert envelope(again_json)["data"]["pinned"] == [
        {"url": upstream.url, "sha": sha, "created": False}
    ]
    assert envelope(again_json)["message"] in click.unstyle(again_text.output)


def test_a_partial_closure_exits_four_either_way_and_lists_the_unfetchable(
    cli: Callable[..., Result], archive: Path, tmp_path: Path
) -> None:
    engine = make_upstream(tmp_path, with_history=False)
    legacy_url, legacy_sha = "http://example.test/acme/legacy", "cd" * 20
    e1 = engine.commit(
        files={"README.md": b"engine\n", ".gitmodules": gitmodules({"legacy": legacy_url})},
        gitlinks={"legacy": legacy_sha},
    )
    add_upstream(archive, engine.url)

    as_json = cli("pin", engine.url, e1, str(archive), "--json")
    as_text = cli("pin", engine.url, e1, str(archive))

    assert as_json.exit_code == as_text.exit_code == 4, as_json.output
    doc = envelope(as_json)
    assert (doc["ok"], doc["exit_code"], doc["fault_domain"]) == (False, 4, "hub-side")
    assert doc["data"]["complete"] is False
    (failed,) = doc["data"]["unfetchable"]
    assert (failed["path"], failed["url"], failed["sha"]) == ("legacy", legacy_url, legacy_sha)
    assert failed["reason"]
    assert {"url": engine.url, "sha": e1, "created": True} in doc["data"]["pinned"]
    text = click.unstyle(as_text.output)
    assert "legacy" in text
    assert legacy_sha in text


def source_block(text: str, url: str) -> list[str]:
    """The human ``sources list`` lines from ``url``'s header to the next source."""
    lines = text.splitlines()
    start = lines.index(url)
    end = next(
        (i for i in range(start + 1, len(lines)) if not lines[i].startswith(" ")), len(lines)
    )
    return lines[start:end]


def test_list_shows_each_pin_with_its_direct_links_and_unresolved_links(
    cli: Callable[..., Result], archive: Path, tmp_path: Path
) -> None:
    engine = make_upstream(tmp_path, with_history=False)
    ggml = make_upstream(tmp_path, repo="ggml", with_history=False)
    g1 = ggml.commit()
    legacy_url, legacy_sha = "http://example.test/acme/legacy", "cd" * 20
    e1 = engine.commit(
        files={
            "README.md": b"engine\n",
            ".gitmodules": gitmodules({"ggml": "../ggml.git", "legacy": legacy_url}),
        },
        gitlinks={"ggml": g1, "legacy": legacy_sha},
    )
    add_upstream(archive, engine.url)
    assert cli("pin", engine.url, e1, str(archive)).exit_code == 4

    listed = cli("list", str(archive))

    assert listed.exit_code == 0, listed.output
    text = click.unstyle(listed.output)
    engine_lines = source_block(text, engine.url)
    assert any(e1 in line for line in engine_lines), engine_lines
    assert any(ggml.url in line and g1 in line for line in engine_lines), engine_lines
    (legacy,) = [line for line in engine_lines if legacy_sha in line]
    assert "legacy" in legacy.replace(legacy_url, "")
    assert legacy_url in legacy
    assert "http" in legacy.replace(legacy_url, "")  # the reason names the refused scheme
    assert any(g1 in line for line in source_block(text, ggml.url))


def test_list_json_writes_every_timestamp_in_the_same_z_form(
    cli: Callable[..., Result], archive: Path, tmp_path: Path
) -> None:
    upstream = make_upstream(tmp_path)
    add_upstream(archive, upstream.url)
    sha = upstream.tip("main")
    assert sha is not None
    assert cli("pin", upstream.url, sha, str(archive)).exit_code == 0

    listed = cli("list", str(archive), "--json")

    assert listed.exit_code == 0, listed.output
    (source,) = envelope(listed)["data"]["sources"]
    (pinned,) = source["pins"]
    stamps = [source["added_at"], source["last_synced_at"], pinned["pinned_at"]]
    assert all(stamp.endswith("Z") and "+00:00" not in stamp for stamp in stamps), stamps
