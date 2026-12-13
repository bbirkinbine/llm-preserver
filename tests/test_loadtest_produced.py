"""``pair test`` on pairings that use a produced version's files (spec 0037 criterion 6).

The qualified id of a pairing filed under a produced id is
``@NAMESPACE/NAME/PAIRING_ID``; the primary's path resolves inside the
version directory (``models/@NAMESPACE/NAME/v<N>/...``); the sandbox,
match rule and result files are unchanged. A produced file that changed
since the pairing (its file pin or its version's recipe pin no longer
matches, it drifted on disk, or the version is gone) refuses at 5
naming the target, as a changed hub file does (decision D3: at test
time the pairing exists, so a change under it is integrity, not bad
input). A version whose record or recipe needs a newer reader exits 1;
only that verdict (``RefOutcome.newer``), never any other note, makes
``pair test`` stop at 1.
In every refusal the sandbox never opens and no result is written.

Runs under the passthrough sandbox (``loadtest_shapes``), so on any OS.

Expected red (test-first): the hub-only ``split_model_file_target`` in
``loadtest/checks.py`` and ``loadtest/paired_files.py`` cannot resolve
an ``@`` target, so every case is refused with code-2 problems today
(``PairingRefusedError`` where a run is expected, behavior asserts on
the codes, or ``DID NOT RAISE`` ``SourceArchiveError`` for exit 1).
"""

import hashlib
import json
import shutil
from collections.abc import Callable
from pathlib import Path

import pytest
from loadtest_shapes import (
    PairShelf,
    RecordingOpener,
    key_values,
    pair_test_request,
    produced_pair_shelf,
    refused_test,
    report_data,
    result_files,
    run_loadtest,
    write_script,
)
from migrate_shapes import Q4_REL
from pairing_shapes import MODEL_ID, model_pairings, pair, request, set_record_file, shelf
from produced_shapes import (
    OUTPUT,
    OUTPUT_REL,
    PRODUCED_ID,
    admit,
    admit_request,
    make_output,
    plant_newer_recipe,
    plant_newer_record,
    read_recipe,
    rewrite_recipe,
    unlock,
    version_path,
)

from llm_preserver.sources.errors import SourceArchiveError

ANSWER = 'echo "answer: 4"\n'
VERSION = f"{PRODUCED_ID}/v1"
"""How every problem about the paired version names it."""
CHANGED = "changed since the pairing"
"""The remedy a changed paired file carries, hub or produced."""


@pytest.fixture
def arch(tmp_path: Path) -> PairShelf:
    return produced_pair_shelf(tmp_path)


def problems_of(error: object) -> list:
    return list(error.problems)  # type: ignore[attr-defined]


# --- a produced pairing runs ---------------------------------------------------


def test_a_pairing_filed_under_a_produced_id_runs_by_its_at_qualified_id(
    arch: PairShelf, tmp_path: Path
) -> None:
    assert arch.qualified_id.startswith(f"{PRODUCED_ID}/")  # precondition: the @ form
    script = write_script(tmp_path / "scripts", ANSWER)

    data = report_data(run_loadtest(arch.root, pair_test_request(arch.qualified_id, script)))

    assert (data["pairing"], data["outcome"]) == (arch.qualified_id, "pass")
    (written,) = result_files(arch.pairing_dir)
    assert Path(data["result_path"]).resolve() == written.resolve()


def test_the_primary_of_a_produced_pairing_resolves_inside_its_version_directory(
    arch: PairShelf, tmp_path: Path
) -> None:
    body = (
        'printf "primary=%s\\n" "$LLM_PRESERVER_PRIMARY"\n'
        'printf "pairing=%s\\n" "$LLM_PRESERVER_PAIRING"\n' + ANSWER
    )
    script = write_script(tmp_path / "scripts", body)

    data = report_data(run_loadtest(arch.root, pair_test_request(arch.qualified_id, script)))

    seen = key_values(data["result"]["stdout_tail"])
    primary = Path(seen["primary"])
    assert primary.is_absolute(), primary
    assert primary.resolve() == (version_path(arch.root) / OUTPUT_REL).resolve()
    assert primary.resolve().is_relative_to(version_path(arch.root).resolve())
    assert primary.read_bytes() == OUTPUT
    assert Path(seen["pairing"]).resolve() == arch.pairing_dir.resolve()


def test_a_hub_pairing_with_an_intact_produced_companion_runs(tmp_path: Path) -> None:
    arch = shelf(tmp_path)
    admit(arch.root, admit_request(arch, make_output(tmp_path)))
    pair(arch.root, request(arch, files=[f"{Q4_REL}:primary", f"{VERSION}/{OUTPUT_REL}:draft"]))
    (pairing_dir,) = model_pairings(arch.root)
    script = write_script(tmp_path / "scripts", ANSWER)

    report = run_loadtest(arch.root, pair_test_request(f"{MODEL_ID}/{pairing_dir.name}", script))

    assert report_data(report)["outcome"] == "pass"
    assert len(result_files(pairing_dir)) == 1


# --- a produced file changed since the pairing: exit 5 -------------------------


def _resized(root: Path) -> None:
    archived = version_path(root) / OUTPUT_REL
    unlock(archived)
    archived.write_bytes(OUTPUT + b" and more")


def _replaced(root: Path) -> None:
    """Same size, new bytes, and a record that agrees: only the pairing's file pin differs."""
    archived = version_path(root) / OUTPUT_REL
    content = bytes(byte ^ 0xFF for byte in OUTPUT)
    unlock(archived)
    archived.write_bytes(content)
    unlock(version_path(root) / "model-record.json")
    set_record_file(version_path(root), OUTPUT_REL, sha256=hashlib.sha256(content).hexdigest())


def _recipe_altered(root: Path) -> None:
    """The recipe no longer hashes to the SHA-256 its own record holds."""
    target = version_path(root) / "recipe" / "recipe.json"
    recipe = read_recipe(version_path(root))
    recipe["note"] = "edited by hand after admission"
    unlock(target)
    target.write_text(json.dumps(recipe, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _recipe_rewritten(root: Path) -> None:
    """Recipe, record and manifest agree: only the pairing's version pin differs."""
    rewrite_recipe(version_path(root), note="the version was rewritten in place")


def _version_gone(root: Path) -> None:
    shutil.rmtree(version_path(root))


@pytest.mark.parametrize(
    "change",
    [_resized, _replaced, _recipe_altered, _recipe_rewritten, _version_gone],
    ids=[
        "file-resized",
        "file-pin-mismatch",
        "recipe-altered",
        "recipe-pin-mismatch",
        "version-gone",
    ],
)
def test_a_produced_file_changed_since_the_pairing_exits_5_naming_the_target(
    arch: PairShelf, tmp_path: Path, change: Callable[[Path], None]
) -> None:
    change(arch.root)
    script = write_script(tmp_path / "scripts", ANSWER)

    error = refused_test(arch.root, pair_test_request(arch.qualified_id, script))

    problems = problems_of(error)
    assert problems, error
    assert error.exit_code == 5  # type: ignore[attr-defined]
    assert {problem.code for problem in problems} == {5}, problems
    for problem in problems:
        assert VERSION in f"{problem.input} {problem.detail}", problem
        assert CHANGED in problem.detail, problem
    assert result_files(arch.pairing_dir) == []


def test_a_changed_produced_companion_of_a_hub_pairing_exits_5(tmp_path: Path) -> None:
    arch = shelf(tmp_path)
    admit(arch.root, admit_request(arch, make_output(tmp_path)))
    pair(arch.root, request(arch, files=[f"{Q4_REL}:primary", f"{VERSION}/{OUTPUT_REL}:draft"]))
    (pairing_dir,) = model_pairings(arch.root)
    _version_gone(arch.root)
    script = write_script(tmp_path / "scripts", ANSWER)

    error = refused_test(arch.root, pair_test_request(f"{MODEL_ID}/{pairing_dir.name}", script))

    (problem,) = problems_of(error)
    assert (problem.code, error.exit_code) == (5, 5)  # type: ignore[attr-defined]
    assert VERSION in f"{problem.input} {problem.detail}"
    assert result_files(pairing_dir) == []


# --- a version needing a newer reader: exit 1 ----------------------------------


@pytest.mark.parametrize(
    "plant", [plant_newer_record, plant_newer_recipe], ids=["newer-record", "newer-recipe"]
)
def test_a_paired_version_needing_a_newer_reader_exits_1_with_an_upgrade_message(
    arch: PairShelf, tmp_path: Path, plant: Callable[[Path], None]
) -> None:
    plant(version_path(arch.root))
    opener = RecordingOpener()
    script = write_script(tmp_path / "scripts", ANSWER)

    with pytest.raises(SourceArchiveError) as info:
        run_loadtest(arch.root, pair_test_request(arch.qualified_id, script), opener=opener)

    assert info.value.exit_code == 1
    assert "upgrade" in str(info.value).lower()
    assert opener.calls == []
    assert result_files(arch.pairing_dir) == []


def test_check_produced_ref_marks_only_a_version_needing_a_newer_reader_as_newer(
    arch: PairShelf,
) -> None:
    from llm_preserver.pairings.models import load_pairing
    from llm_preserver.verify.produced_refs import check_produced_ref

    (paired,) = load_pairing(arch.pairing_dir).files
    assert paired.version is not None

    def outcome() -> object:
        return check_produced_ref(arch.root, paired.ref, paired.version, "f", "the pairing")  # type: ignore[arg-type]

    intact = outcome()
    plant_newer_recipe(version_path(arch.root))
    newer = outcome()

    assert (intact.newer, intact.notes, intact.problems) == (False, [], [])  # type: ignore[attr-defined]
    assert newer.newer is True  # type: ignore[attr-defined]
    assert "schema" in " ".join(newer.notes).lower()  # type: ignore[attr-defined]


def test_pair_test_treats_a_note_that_is_not_newer_as_no_reason_to_stop(
    arch: PairShelf, monkeypatch: pytest.MonkeyPatch
) -> None:
    from llm_preserver.loadtest.paired_files import check_paired_files
    from llm_preserver.pairings.models import load_pairing
    from llm_preserver.pairings.problems import Findings
    from llm_preserver.verify.produced_refs import RefOutcome

    monkeypatch.setattr(
        "llm_preserver.loadtest.paired_files.check_produced_ref",
        lambda *_args: RefOutcome(notes=["an informational note"]),
    )
    findings = Findings()

    check_paired_files(arch.root, load_pairing(arch.pairing_dir), findings)

    assert findings.problems == []
