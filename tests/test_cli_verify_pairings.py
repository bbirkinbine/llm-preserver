"""``verify`` wiring for pairings (spec 0033 criteria 8, 10).

The per-pairing checks are pinned in ``test_verify_pairings.py``; these
tests pin what only the command shows: any failed pairing exits 5 and
is named (``<model_id>`` and the pairing id on one line); ``--quick``
keeps every pairing check; ``--repo`` checks only pairings keyed by that
model; a newer ``pairing.json`` is reported as newer and exits 1 unless
something exits 5 (plan read-back default, as for a newer
``sources.json``); an incomplete closure is shown as ``closure
incomplete`` on the pairing's line and does not change the exit code.

Each damaged pairing is one only the pairing check can see (a
``pairing.json`` that does not parse), so the model and source audits
stay clean and the exit code is the pairing check's alone.

Spec 0034 criterion 6: an archive with no models and no ``sources/``
but with pairings is not "empty": ``verify`` reports the pairings
(every referenced file and commit is now missing) under a ``no models
(pairings only)`` line and exits as the pairing checks decide.

Expected red (test-first): ``verify`` does not check pairings yet
(behavior-level AssertionError on the exit code or the output).
"""

import shutil
from pathlib import Path

import click
import pytest
from git_shapes import gitmodules, make_upstream
from migrate_shapes import Q4_REL
from pairing_shapes import (
    COMPANION_ID,
    MODEL_ID,
    Shelf,
    corrupt_sources_json,
    pair,
    read_pairing,
    request,
    shelf,
    supersede,
    write_pairing,
)
from produced_shapes import (
    OUTPUT_REL,
    PRODUCED_ID,
    admit,
    admit_request,
    make_output,
    rewrite_recipe,
    version_path,
)
from sources_shapes import add_upstream
from typer.testing import CliRunner, Result

from llm_preserver.cli import app

runner = CliRunner()


@pytest.fixture
def arch(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Shelf:
    monkeypatch.delenv("LLM_PRESERVER_ARCHIVE", raising=False)
    built = shelf(tmp_path)
    pair(built.root, request(built))
    return built


def verify(arch: Shelf, *argv: str) -> tuple[Result, str]:
    result = runner.invoke(app, ["verify", str(arch.root), *argv])
    return result, click.unstyle(result.output)


def corrupt(arch: Shelf, name: str = "2026-01-05-llama.cpp") -> Path:
    bad = arch.root / "pairings" / MODEL_ID / name
    bad.mkdir()
    (bad / "pairing.json").write_text("{not json", encoding="utf-8")
    return bad


def lines_naming(out: str, pairing_id: str) -> list[str]:
    return [line for line in out.splitlines() if MODEL_ID in line and pairing_id in line]


@pytest.mark.parametrize("argv", [[], ["--quick"]], ids=["full", "quick"])
def test_a_failed_pairing_exits_five_naming_it_with_or_without_quick(
    arch: Shelf, argv: list[str]
) -> None:
    bad = corrupt(arch)

    result, out = verify(arch, *argv)

    assert result.exit_code == 5, out
    assert lines_naming(out, bad.name), out


def test_repo_checks_only_the_pairings_keyed_by_that_model(arch: Shelf) -> None:
    bad = corrupt(arch)

    other, other_out = verify(arch, "--repo", COMPANION_ID)
    keyed, keyed_out = verify(arch, "--repo", MODEL_ID)

    assert other.exit_code == 0, other_out
    assert bad.name not in other_out
    assert keyed.exit_code == 5, keyed_out
    assert lines_naming(keyed_out, bad.name), keyed_out


@pytest.mark.parametrize(("also_corrupt", "code"), [(False, 1), (True, 5)])
def test_a_newer_pairing_is_reported_as_newer_and_exits_one_unless_something_exits_five(
    arch: Shelf, also_corrupt: bool, code: int
) -> None:
    (recorded,) = (arch.root / "pairings" / MODEL_ID).iterdir()
    newer = recorded.parent / "2026-01-05-llama.cpp"
    write_pairing(newer, {**read_pairing(recorded), "schema_version": 3, "id": newer.name})
    if also_corrupt:
        corrupt(arch, "2026-01-06-llama.cpp")

    result, out = verify(arch)

    assert result.exit_code == code, out
    named = lines_naming(out, newer.name)
    assert named, out
    assert all("newer" in line for line in named), named


def test_an_incomplete_closure_is_shown_on_the_pairings_line_and_exits_zero(
    arch: Shelf, tmp_path: Path
) -> None:
    engine = make_upstream(tmp_path, owner="turboderp-org", repo="exllamav3", with_history=False)
    sha = engine.commit(
        files={
            "README.md": b"engine\n",
            ".gitmodules": gitmodules({"legacy": "http://example.test/acme/legacy"}),
        },
        gitlinks={"legacy": "cd" * 20},
    )
    add_upstream(arch.root, engine.url)
    partial = pair(arch.root, request(arch, engine=engine.url, commit=sha))

    result, out = verify(arch)

    assert result.exit_code == 0, out
    assert any("closure incomplete" in line for line in lines_naming(out, partial.id)), out  # type: ignore[attr-defined]


# --- Current behavior the pairing checks must keep (passes before and after). ---


def test_an_intact_pairing_with_a_tests_subdirectory_exits_zero(arch: Shelf) -> None:
    (recorded,) = (arch.root / "pairings" / MODEL_ID).iterdir()
    (recorded / "tests").mkdir()
    (recorded / "tests" / "run.json").write_text("{not a pairing", encoding="utf-8")

    result, out = verify(arch)

    assert result.exit_code == 0, out


# --- Pass 3a review (spec 0033 Standing decisions; criterion 10). ---


def only_pairing_id(arch: Shelf) -> str:
    (recorded,) = (arch.root / "pairings" / MODEL_ID).iterdir()
    return recorded.name


def test_repo_with_no_keyed_pairing_does_not_read_sources_json(arch: Shelf) -> None:
    # Regression: before pairings, 'verify --repo' never read sources.json.
    corrupt_sources_json(arch.root)

    result, out = verify(arch, "--repo", COMPANION_ID)

    assert result.exit_code == 0, out


def test_quick_still_finds_a_referenced_file_gone_from_disk(arch: Shelf) -> None:
    (arch.root / "models" / MODEL_ID / Q4_REL).unlink()

    result, out = verify(arch, "--quick")

    assert result.exit_code == 5, out
    named = lines_naming(out, only_pairing_id(arch))
    assert named, out
    assert all("problem" in line for line in named), named


def test_after_a_replace_the_pairing_is_intact_and_its_line_names_the_superseded_copy(
    arch: Shelf,
) -> None:
    dated = supersede(arch.root, MODEL_ID, Q4_REL, b"q4 weight bytes, requantized")

    result, out = verify(arch)

    assert result.exit_code == 0, out
    assert any("intact" in line for line in lines_naming(out, only_pairing_id(arch))), out
    assert dated in out


def test_a_pinned_commit_git_cannot_check_exits_three(
    arch: Shelf, monkeypatch: pytest.MonkeyPatch
) -> None:
    from llm_preserver.sources.errors import SourceEnvError

    def no_git() -> str:
        raise SourceEnvError("git is not installed (no 'git' on PATH)")

    monkeypatch.setattr("llm_preserver.sources.git._resolve_git", no_git)

    # --repo skips the engine-source audit, so the exit is the pairings'.
    result, out = verify(arch, "--repo", MODEL_ID)

    assert result.exit_code == 3, out
    assert any("not fully checked" in line for line in lines_naming(out, only_pairing_id(arch)))


def test_a_symlinked_pairings_directory_exits_one(arch: Shelf, tmp_path: Path) -> None:
    elsewhere = tmp_path / "elsewhere"
    (arch.root / "pairings").rename(elsewhere)
    (arch.root / "pairings").symlink_to(elsewhere, target_is_directory=True)

    result, out = verify(arch)

    assert result.exit_code == 1, out
    assert "symlink" in out


# --- Spec 0034 criterion 6: an archive holding only pairings. ---


def test_an_archive_with_only_pairings_reports_them_and_exits_five(arch: Shelf) -> None:
    for owner in (arch.root / "models").iterdir():
        shutil.rmtree(owner)
    shutil.rmtree(arch.root / "sources")
    paired = only_pairing_id(arch)

    result, out = verify(arch)

    assert result.exit_code == 5, out
    assert "archive is empty" not in out, out
    assert "no models (pairings only)" in out.splitlines(), out
    (line,) = lines_naming(out, paired)
    assert "problem" in line, out
    assert Q4_REL in out, out


# --- Spec 0037 criterion 9: a broken produced reference (rule: test_verify_pairings_produced). ---


def test_a_pairing_whose_produced_version_was_rewritten_exits_five_naming_it(
    arch: Shelf, tmp_path: Path
) -> None:
    admit(arch.root, admit_request(arch, make_output(tmp_path)))
    produced = pair(
        arch.root, request(arch, model_id=PRODUCED_ID, files=[f"v1/{OUTPUT_REL}:primary"])
    )
    # The version stays self-consistent, so only the pairing's pin sees the change.
    rewrite_recipe(version_path(arch.root), note="the version was rewritten in place")

    result, out = verify(arch)

    assert result.exit_code == 5, out
    named = [line for line in out.splitlines() if PRODUCED_ID in line and produced.id in line]  # type: ignore[attr-defined]
    assert named, out
    assert all("problem" in line for line in named), named


def test_repo_of_a_produced_id_checks_only_the_pairings_filed_under_it(
    arch: Shelf, tmp_path: Path
) -> None:
    admit(arch.root, admit_request(arch, make_output(tmp_path)))
    produced = pair(
        arch.root, request(arch, model_id=PRODUCED_ID, files=[f"v1/{OUTPUT_REL}:primary"])
    )
    bad = corrupt(arch)  # a broken hub pairing the produced --repo must not see

    result, out = verify(arch, "--repo", PRODUCED_ID)

    assert result.exit_code == 0, out
    lines = out.splitlines()
    assert f"pairing {PRODUCED_ID} {produced.id}  intact" in lines, out  # type: ignore[attr-defined]
    assert bad.name not in out
    assert not [line for line in lines if line.startswith(f"pairing {MODEL_ID} ")], out
