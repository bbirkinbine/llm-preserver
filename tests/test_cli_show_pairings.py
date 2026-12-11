"""``show`` lists pairings (spec 0033 criteria 8, 8a).

Criterion 8: ``show MODEL_ID`` lists every pairing that references the
model's files, companions included, with the engine URL, the engine
commit, and the role that model's file plays. A pairing that names
none of the model's files is not listed.

Criterion 8a: ``show URL`` takes a declared source URL instead and
lists its pins and, under each pin, the pairings that use it (as
engine or as a dependency). "Under each pin" is pinned as: the
nearest pin SHA at or above a pairing id's line is the pin that
pairing uses. An undeclared URL exits 1, as ``show``'s other errors do
(``fail``), naming the URL and saying it is not declared, never the
model-id shape error.

The ``file://`` seam ``llm_preserver.cli.sources_cmd.URL_POLICY`` is
patched as in ``test_cli_pair.py``: these upstreams are ``file://``
URLs. Output is ``click.unstyle``d before substring asserts.

Spec 0034 criterion 3: ``show URL`` prints ``last sync failed: <date>:
<error>`` whenever the source has a recorded sync failure, even one a
later success followed.

Expected red (test-first): ``show`` reads no pairings and takes no URL
yet (behavior-level AssertionError; a URL is refused as a model id).
"""

import re
from pathlib import Path

import click
import pytest
from git_shapes import git
from migrate_shapes import Q4_REL
from pairing_shapes import (
    COMPANION_ARG,
    COMPANION_ID,
    MMPROJ_REL,
    MODEL_ID,
    Shelf,
    pair,
    request,
    shelf,
)
from sources_shapes import file_policy, pin, plant_sync_failure
from typer.testing import CliRunner, Result

from llm_preserver.cli import app

runner = CliRunner()


@pytest.fixture(autouse=True)
def _cli_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LLM_PRESERVER_ARCHIVE", raising=False)
    monkeypatch.setattr("llm_preserver.cli.sources_cmd.URL_POLICY", file_policy())


@pytest.fixture
def arch(tmp_path: Path) -> Shelf:
    return shelf(tmp_path)


def show(root: Path, target: str) -> tuple[Result, str]:
    result = runner.invoke(app, ["show", target, str(root)])
    return result, click.unstyle(result.output)


def pin_above(out: str, pairing_id: str, pins: list[str]) -> str | None:
    """The pin SHA on the nearest line at or above ``pairing_id``'s first line."""
    lines = out.splitlines()
    at = next((i for i, line in enumerate(lines) if pairing_id in line), None)
    if at is None:
        return None
    for line in reversed(lines[: at + 1]):
        named = [sha for sha in pins if sha in line]
        if named:
            return named[0]
    return None


# --- show MODEL_ID (criterion 8). ---


def test_show_model_lists_every_pairing_with_engine_commit_and_role(arch: Shelf) -> None:
    first = pair(arch.root, request(arch, files=[f"{Q4_REL}:primary"]))
    second = pair(arch.root, request(arch, files=[f"{Q4_REL}:primary", f"{MMPROJ_REL}:projector"]))

    result, out = show(arch.root, MODEL_ID)

    assert result.exit_code == 0, out
    assert first.id in out, out  # type: ignore[attr-defined]
    assert second.id in out, out  # type: ignore[attr-defined]
    assert arch.engine.url in out, out
    assert arch.engine_sha in out, out
    assert "primary" in out, out
    assert "projector" in out, out


def test_show_companion_lists_only_the_pairings_naming_its_files_with_its_role(
    arch: Shelf,
) -> None:
    alone = pair(arch.root, request(arch, files=[f"{Q4_REL}:primary"]))
    with_draft = pair(
        arch.root, request(arch, files=[f"{Q4_REL}:primary", f"{COMPANION_ARG}:draft"])
    )

    result, out = show(arch.root, COMPANION_ID)

    assert result.exit_code == 0, out
    assert with_draft.id in out, out  # type: ignore[attr-defined]
    # Same day and engine: the ids are X and X-2, so match X as a whole token.
    standalone = rf"{re.escape(alone.id)}(?![-\w])"  # type: ignore[attr-defined]
    assert re.search(standalone, out) is None, out
    assert arch.engine.url in out, out
    assert arch.engine_sha in out, out
    assert "draft" in out, out


# --- show URL (criterion 8a). ---


def test_show_url_lists_each_pin_with_the_pairings_that_use_it(arch: Shelf) -> None:
    paired = pair(arch.root, request(arch))
    older = git("--git-dir", str(arch.engine.bare), "rev-parse", "main~1")
    pin(arch.root, arch.engine.url, older)  # a pin no pairing uses

    result, out = show(arch.root, arch.engine.url)

    assert result.exit_code == 0, out
    assert arch.engine_sha in out, out
    assert older in out, out
    assert pin_above(out, paired.id, [arch.engine_sha, older]) == arch.engine_sha, out  # type: ignore[attr-defined]


def test_show_url_of_a_dependency_lists_the_pairings_that_depend_on_it(arch: Shelf) -> None:
    paired = pair(arch.root, request(arch, depends=[f"{arch.dep.url}@{arch.dep_sha}"]))

    result, out = show(arch.root, arch.dep.url)

    assert result.exit_code == 0, out
    assert pin_above(out, paired.id, [arch.dep_sha]) == arch.dep_sha, out  # type: ignore[attr-defined]


def test_show_url_not_declared_exits_one_naming_it(arch: Shelf) -> None:
    url = "https://github.com/nobody/no-such-engine"

    result, out = show(arch.root, url)

    assert result.exit_code == 1, out
    assert url in out, out
    assert "not declared" in out, out
    assert "model id must look like" not in out, out


def test_show_url_prints_the_recorded_sync_failure_with_its_date_and_error(arch: Shelf) -> None:
    error = "fetching the engine failed: fatal: could not read from remote repository"
    # A later sync succeeded: show prints the field whenever it is set.
    plant_sync_failure(
        arch.root,
        arch.engine.url,
        at="2026-12-01T10:00:00Z",
        error=error,
        synced_at="2026-12-02T09:00:00Z",
    )

    failed, failed_out = show(arch.root, arch.engine.url)
    clean, clean_out = show(arch.root, arch.dep.url)

    assert failed.exit_code == clean.exit_code == 0, failed_out
    lines = failed_out.splitlines()
    assert f"last sync failed: 2026-12-01: {error}" in lines, failed_out
    assert lines.index("last synced: 2026-12-02") < lines.index(
        f"last sync failed: 2026-12-01: {error}"
    ), failed_out
    assert "last sync failed" not in clean_out, clean_out
