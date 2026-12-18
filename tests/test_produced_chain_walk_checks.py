"""The walk checks what ``verify`` checks, the shown version included (spec 0039 criteria 1-3).

The shown version gets the version-level checks a produced input gets:
its ``recipe.json`` must still hash to the SHA-256 its record holds, or
its line carries that ``problem:`` and nothing is walked below it (its
inputs come from the unchecked recipe). So one ``show`` can no longer
print "unbroken" for a version and "broken" for a later one on the same
tampered bytes.

A recipe input whose target does not parse in the form its kind needs
(only a hand-edited or newer recipe can hold one) is a problem, never a
crash: a produced input prints ``verify``'s form text, a hub input the
parse error, and ``show`` still exits 0 and prints the later versions.

Each produced-edge problem equals ``verify_produced``'s problem for the
same input with its ``input <target>: `` prefix removed, computed from
the same archive (no copied strings). A hub record with a higher
``record_schema_version`` that still loads is read, as ``verify`` reads it.

Expected red (test-first): the walker starts from ``entry.recipe``
without re-hashing it, and splits an input's target without catching
its ``ValueError``.
"""

import json
from collections.abc import Callable
from pathlib import Path

import click
import pytest
from lineage_shapes import (
    FIRST,
    PRODUCED_BREAKS,
    SECOND,
    chain,
    produced_file,
    produced_input,
    rendered,
    set_hub_provenance,
    walk,
)
from migrate_shapes import Q4_REL, sha256_hex
from pairing_shapes import MODEL_ID, Shelf
from produced_shapes import (
    INPUT_ARG,
    PRODUCED_ID,
    admit_version,
    edit_hub_record,
    produced_shelf,
    read_recipe,
    read_record,
    rewrite_recipe,
    unlock,
    version_path,
)
from typer.testing import CliRunner

from llm_preserver.cli import app

FORM = "an input from a produced version is @NAMESPACE/NAME/v<N>/PATH"


@pytest.fixture(autouse=True)
def _no_archive_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LLM_PRESERVER_ARCHIVE", raising=False)


@pytest.fixture
def arch(tmp_path: Path) -> Shelf:
    """``@acme/b`` v1 made from ``@acme/a`` v1's output, made from the hub Q4 file."""
    built = produced_shelf(tmp_path)
    chain(built, tmp_path)
    return built


def tamper_recipe(version_dir: Path) -> Path:
    """Change the version's recipe ``command`` in place, leaving its record's SHA-256 alone."""
    recipe = version_dir / "recipe" / "recipe.json"
    content = read_recipe(version_dir)
    content["command"] = "a command nobody ran"
    unlock(recipe)
    recipe.write_text(json.dumps(content, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    held = read_record(version_dir)["produced"]["recipe_sha256"]
    assert sha256_hex(recipe.read_bytes()) != held  # a real mismatch, still a valid recipe
    return recipe


def shown(root: Path, produced_id: str) -> list[str]:
    """``show <produced_id>`` output lines; the command must exit 0."""
    result = CliRunner().invoke(app, ["show", produced_id, str(root)])
    out = click.unstyle(result.output)
    assert result.exit_code == 0, out
    return out.splitlines()


def section(lines: list[str], version: int) -> list[str]:
    """The lines from ``## v<version>`` up to the next ``## `` heading."""
    (start,) = [i for i, line in enumerate(lines) if line.startswith(f"## v{version}")]
    following = [i for i, line in enumerate(lines) if i > start and line.startswith("## ")]
    return lines[start : following[0] if following else len(lines)]


# --- Criterion 1: the shown version's own recipe is re-hashed. ---


def test_a_tampered_recipe_of_the_shown_version_is_its_problem_and_nothing_is_walked(
    tmp_path: Path,
) -> None:
    built = produced_shelf(tmp_path)
    admit_version(built, tmp_path)
    recipe = tamper_recipe(version_path(built.root))
    detail = f"{recipe} no longer matches the recipe SHA-256 its version's record holds"

    node, tally = walk(built.root)

    assert node.problems == [detail], node.problems  # type: ignore[attr-defined]
    assert node.children == []  # type: ignore[attr-defined]
    assert (tally.problems, tally.steps, tally.roots) == (1, 0, set())  # type: ignore[attr-defined]
    assert rendered(built.root)[1:5] == [
        f"    {PRODUCED_ID} v1",
        f"      problem: {detail}",
        "  lineage: broken (1 problem(s))",
        "  (checked from records and sizes; run verify --repo on each id above to re-hash)",
    ]


def test_one_show_never_calls_a_tampered_version_unbroken_and_its_child_broken(
    tmp_path: Path,
) -> None:
    built = produced_shelf(tmp_path)
    chain(built, tmp_path, depth=1)
    admit_version(built, tmp_path, b"a v2 bytes", produced_id=FIRST, inputs=[produced_file(FIRST)])
    tamper_recipe(version_path(built.root, 1, FIRST))

    lines = shown(built.root, FIRST)

    assert "  lineage: broken (1 problem(s))" in section(lines, 1), lines
    assert "  lineage: broken (1 problem(s))" in section(lines, 2), lines
    assert not any("unbroken" in line for line in lines), lines


# --- Criterion 2: an input target that does not parse is a problem, never a crash. ---


def _produced_input_with_a_hub_target(root: Path) -> dict:
    item = produced_input(root, FIRST)
    item["file"]["target"] = INPUT_ARG
    return item


def _hub_input_with_a_produced_target(root: Path) -> dict:
    item = produced_input(root, FIRST)
    del item["version"]
    return item


def _hub_input_of_kind_commit(root: Path) -> dict:
    target = "https://example.invalid/tool.git"
    file_ref = {"kind": "commit", "pin": "a" * 40, "ref_version": 1, "target": target}
    return {"file": file_ref | {"target_schema_version": 1}}


def _parse_error(target: str) -> str:
    """What splitting ``target`` as a hub ``<owner>/<repo>/<path>`` raises."""
    from llm_preserver.references import split_model_file_target

    with pytest.raises(ValueError, match=r".") as info:
        split_model_file_target(target)
    return str(info.value)


def test_a_produced_input_naming_a_hub_file_is_the_form_problem(arch: Shelf) -> None:
    rewrite_recipe(
        version_path(arch.root, 1, SECOND), inputs=[_produced_input_with_a_hub_target(arch.root)]
    )

    node, tally = walk(arch.root, 1, SECOND)

    (made_from,) = node.children  # type: ignore[attr-defined]
    assert made_from.problems == [FORM], made_from.problems
    assert made_from.children == []
    assert tally.problems == 1  # type: ignore[attr-defined]


@pytest.mark.parametrize(
    "build",
    [
        pytest.param(_hub_input_with_a_produced_target, id="hub-input-with-an-at-target"),
        pytest.param(_hub_input_of_kind_commit, id="hub-input-of-kind-commit"),
    ],
)
def test_a_hub_input_whose_target_is_not_owner_repo_path_is_its_parse_error(
    arch: Shelf, build: Callable[[Path], dict]
) -> None:
    item = build(arch.root)
    rewrite_recipe(version_path(arch.root, 1, SECOND), inputs=[item])

    node, tally = walk(arch.root, 1, SECOND)

    (bad,) = node.children  # type: ignore[attr-defined]
    (problem,) = bad.problems
    assert _parse_error(item["file"]["target"]) in problem, problem
    assert bad.children == []
    assert tally.problems == 1  # type: ignore[attr-defined]


@pytest.mark.parametrize(
    "build",
    [
        pytest.param(_produced_input_with_a_hub_target, id="produced-input-with-a-hub-target"),
        pytest.param(_hub_input_with_a_produced_target, id="hub-input-with-an-at-target"),
        pytest.param(_hub_input_of_kind_commit, id="hub-input-of-kind-commit"),
    ],
)
def test_show_reports_an_unparseable_input_and_still_prints_later_versions(
    arch: Shelf, tmp_path: Path, build: Callable[[Path], dict]
) -> None:
    admit_version(arch, tmp_path, b"b v2 bytes", produced_id=SECOND, inputs=[produced_file(FIRST)])
    rewrite_recipe(version_path(arch.root, 1, SECOND), inputs=[build(arch.root)])

    lines = shown(arch.root, SECOND)

    assert "  lineage: broken (1 problem(s))" in section(lines, 1), lines
    if build is _produced_input_with_a_hub_target:
        # The unparsed input prints its raw target, its problem two deeper.
        block = section(lines, 1)
        at = block.index(f"      {INPUT_ARG}")
        form = "an input from a produced version is @NAMESPACE/NAME/v<N>/PATH"
        assert block[at + 1] == f"        problem: {form}", block
    later = "  lineage: complete, but 1 root file(s) are not hub-verified"
    assert later in section(lines, 2), lines


# --- Criterion 2: each produced-edge problem is verify's, without its prefix. ---


@pytest.mark.parametrize("breaks", PRODUCED_BREAKS)
def test_each_produced_edge_problem_is_verifys_problem_without_its_input_prefix(
    arch: Shelf, breaks: Callable[[Path], str]
) -> None:
    from llm_preserver.produced.ids import ProducedId
    from llm_preserver.verify.produced import verify_produced

    breaks(arch.root)

    node, _ = walk(arch.root, 1, SECOND)
    report = verify_produced(arch.root, produced_id=ProducedId.parse(SECOND))

    (check,) = [found for found in report.versions if found.version == 1]
    prefix = f"input {produced_file(FIRST)}: "
    said = [problem.text for problem in check.problems]
    from_verify = [text.removeprefix(prefix) for text in said if text.startswith(prefix)]
    assert from_verify, check.problems
    (made_from,) = node.children  # type: ignore[attr-defined]
    assert made_from.problems == from_verify


# --- Criterion 3: a hub record reads exactly as verify reads it. ---


def test_a_hub_record_with_a_higher_schema_that_still_loads_is_read_normally(
    tmp_path: Path,
) -> None:
    built = produced_shelf(tmp_path)
    admit_version(built, tmp_path)
    set_hub_provenance(built.root, Q4_REL, "verified")
    from llm_preserver.records import RECORD_SCHEMA_VERSION

    edit_hub_record(built.root, record_schema_version=RECORD_SCHEMA_VERSION + 1)

    node, tally = walk(built.root)
    lines = rendered(built.root)

    (root_file,) = node.children  # type: ignore[attr-defined]
    assert (root_file.problems, root_file.unchecked) == ([], [])
    assert lines[2] == f"      {MODEL_ID}  {Q4_REL}  hub-verified", lines
    assert "  lineage: unbroken back to hub hashes (1 step(s), 1 hub root(s))" in lines
    assert not any("not checked" in line for line in lines), lines
    assert (tally.problems, tally.unchecked) == (0, 0)  # type: ignore[attr-defined]
