"""``remove`` respects pairings (spec 0033 criterion 9).

``remove`` refuses to delete any model file a pairing references,
naming the pairings, and deletes nothing in that run; there is no
``--force``. A planned file is referenced when a pairing names it by
(model, path) or by (model, SHA-256), so the superseded copy a
``pull --replace`` moved aside (spec 0027), which a pairing still pins
by SHA, is protected too. A ``pairing.json`` this tool cannot read
(unreadable or newer) anywhere in the archive makes ``remove`` fail
closed at exit 1, naming it: the tool cannot prove the file is
unreferenced (plan read-back default).

API pinned here: ``plan_removal`` raises the planned
``llm_preserver.remove.pairing_guard.PairedFilesError`` (``pairings``:
the sorted ``(model_id, pairing_id)`` pairs referencing a planned
file), which the CLI maps to exit 2; a pairing it cannot read raises
``RemoveError`` (exit 1). One CLI wiring test at the end.

Expected red (test-first): ``llm_preserver.remove.pairing_guard`` does
not exist (ModuleNotFoundError naming the planned module), or
``plan_removal``/``remove`` does not refuse (behavior-level).
"""

import logging
from pathlib import Path

import click
import pytest
from migrate_shapes import Q4_REL, Q8_REL, tree_snapshot
from pairing_shapes import (
    COMPANION_ARG,
    COMPANION_ID,
    COMPANION_REL,
    MMPROJ_REL,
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
from typer.testing import CliRunner

from llm_preserver.cli import app
from llm_preserver.remove import RemoveError, plan_removal

runner = CliRunner()


@pytest.fixture
def arch(tmp_path: Path) -> Shelf:
    return shelf(tmp_path)


def paired_error() -> type[Exception]:
    from llm_preserver.remove.pairing_guard import PairedFilesError

    return PairedFilesError


@pytest.mark.parametrize("include", [None, ["gguf/*Q4*"]], ids=["whole-model", "pattern"])
def test_removing_a_paired_file_is_refused_naming_the_pairing(
    arch: Shelf, include: list[str] | None
) -> None:
    result = pair(arch.root, request(arch))

    with pytest.raises(paired_error()) as info:
        plan_removal(arch.root, MODEL_ID, include)

    assert info.value.pairings == [(MODEL_ID, result.id)]  # type: ignore[attr-defined]
    assert result.id in str(info.value)  # type: ignore[attr-defined]


def test_a_companion_models_paired_file_is_refused_though_filed_under_another_model(
    arch: Shelf,
) -> None:
    result = pair(arch.root, request(arch, files=[f"{Q4_REL}:primary", f"{COMPANION_ARG}:draft"]))

    with pytest.raises(paired_error()) as info:
        plan_removal(arch.root, COMPANION_ID, None)

    assert info.value.pairings == [(MODEL_ID, result.id)]  # type: ignore[attr-defined]


@pytest.mark.parametrize(
    "pattern",
    [f"{Q4_REL}.superseded-*", Q4_REL],
    ids=["superseded-copy-matched-by-sha", "replaced-file-matched-by-path"],
)
def test_after_a_replace_both_the_old_copy_and_the_path_stay_protected(
    arch: Shelf, pattern: str
) -> None:
    # The pairing pins Q4_REL's old bytes. After pull --replace the old
    # bytes sit at a dated path (same SHA) and Q4_REL holds new bytes
    # (same path): each is referenced, by one of the two keys.
    result = pair(arch.root, request(arch))
    supersede(arch.root, MODEL_ID, Q4_REL, b"q4 weight bytes, requantized")

    with pytest.raises(paired_error()) as info:
        plan_removal(arch.root, MODEL_ID, [pattern])

    assert info.value.pairings == [(MODEL_ID, result.id)]  # type: ignore[attr-defined]


def test_a_paired_model_with_an_unreadable_record_is_still_refused(arch: Shelf) -> None:
    result = pair(arch.root, request(arch))
    (arch.root / "models" / MODEL_ID / "model-record.json").write_text("{", encoding="utf-8")

    with pytest.raises(paired_error()) as info:
        plan_removal(arch.root, MODEL_ID, None)

    assert info.value.pairings == [(MODEL_ID, result.id)]  # type: ignore[attr-defined]


@pytest.mark.parametrize("kind", ["unreadable", "newer"])
def test_a_pairing_this_tool_cannot_read_fails_remove_closed_naming_it(
    arch: Shelf, kind: str
) -> None:
    # Filed under the companion, so only "cannot prove the file is
    # unreferenced" explains a refusal to remove MODEL_ID's projector.
    result = pair(arch.root, request(arch))
    bad = arch.root / "pairings" / COMPANION_ID / "2026-01-05-llama.cpp"
    if kind == "unreadable":
        bad.mkdir(parents=True)
        (bad / "pairing.json").write_text("{not json", encoding="utf-8")
    else:
        stored = read_pairing(Path(result.path))  # type: ignore[attr-defined]
        write_pairing(bad, {**stored, "schema_version": 3, "id": bad.name})

    with pytest.raises(RemoveError) as info:
        plan_removal(arch.root, MODEL_ID, [MMPROJ_REL])

    assert bad.name in str(info.value)
    assert not isinstance(info.value, paired_error())


def test_cli_remove_refuses_a_paired_file_at_exit_two_and_deletes_nothing(
    arch: Shelf, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("LLM_PRESERVER_ARCHIVE", raising=False)
    result = pair(arch.root, request(arch))
    before = tree_snapshot(arch.root)

    run = runner.invoke(app, ["remove", MODEL_ID, str(arch.root), "--yes"])

    out = click.unstyle(run.output)
    assert run.exit_code == 2, out
    assert result.id in out  # type: ignore[attr-defined]
    assert f"removed {MODEL_ID}" not in out
    assert tree_snapshot(arch.root) == before


# --- Current behavior the guard must keep (passes before and after). ---


@pytest.mark.parametrize(
    ("model_id", "include", "planned"),
    [
        (MODEL_ID, [MMPROJ_REL], {MMPROJ_REL}),
        (COMPANION_ID, None, {Q8_REL, COMPANION_REL}),
    ],
    ids=["unpaired-file-of-a-paired-model", "unpaired-model"],
)
def test_files_no_pairing_references_are_still_removable(
    arch: Shelf, model_id: str, include: list[str] | None, planned: set[str]
) -> None:
    pair(arch.root, request(arch))

    plan = plan_removal(arch.root, model_id, include)

    assert {entry.path for entry in plan.files} == planned


# --- Pass 3a review (spec 0033 criterion 9). ---


def remove_cli(arch: Shelf, model_id: str, *extra: str) -> tuple[int, str]:
    run = runner.invoke(app, ["remove", model_id, str(arch.root), "--yes", *extra])
    return run.exit_code, click.unstyle(run.output)


def test_a_case_variant_model_id_is_still_refused_at_exit_two(
    arch: Shelf, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("LLM_PRESERVER_ARCHIVE", raising=False)
    variant = MODEL_ID.upper()
    if not (arch.root / "models" / variant).is_dir():
        pytest.skip("case-sensitive filesystem: the variant names no model")
    result = pair(arch.root, request(arch))
    before = tree_snapshot(arch.root)

    code, out = remove_cli(arch, variant)

    assert code == 2, out
    assert result.id in out  # type: ignore[attr-defined]
    assert tree_snapshot(arch.root) == before


def test_a_referenced_file_wins_over_an_unreadable_pairing_at_exit_two(
    arch: Shelf, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("LLM_PRESERVER_ARCHIVE", raising=False)
    result = pair(arch.root, request(arch))
    bad = arch.root / "pairings" / COMPANION_ID / "2026-01-05-llama.cpp"
    bad.mkdir(parents=True)
    (bad / "pairing.json").write_text("{not json", encoding="utf-8")

    code, out = remove_cli(arch, MODEL_ID)

    assert code == 2, out
    assert result.id in out  # type: ignore[attr-defined]


def test_a_symlinked_pairings_directory_fails_remove_at_exit_one(
    arch: Shelf, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.delenv("LLM_PRESERVER_ARCHIVE", raising=False)
    pair(arch.root, request(arch))
    elsewhere = tmp_path / "elsewhere"
    (arch.root / "pairings").rename(elsewhere)
    (arch.root / "pairings").symlink_to(elsewhere, target_is_directory=True)
    before = tree_snapshot(arch.root)

    code, out = remove_cli(arch, COMPANION_ID)

    assert code == 1, out
    assert "symlink" in out
    assert tree_snapshot(arch.root) == before


def test_remove_does_not_warn_about_an_unreadable_sources_json(
    arch: Shelf, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    # The guard never needs closure state, so a broken sources.json is
    # not remove's business (verify reports it).
    monkeypatch.delenv("LLM_PRESERVER_ARCHIVE", raising=False)
    pair(arch.root, request(arch))
    corrupt_sources_json(arch.root)

    with caplog.at_level(logging.INFO):
        code, out = remove_cli(arch, MODEL_ID, "--include", MMPROJ_REL)

    assert code == 0, out
    assert [r.getMessage() for r in caplog.records if r.name.startswith("llm_preserver.pair")] == []
