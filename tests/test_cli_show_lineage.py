"""``show @NS/NAME`` prints each readable version's lineage (spec 0039 criteria 1, 6, 7).

The ``lineage:`` block sits after the version's recipe lines and right
before its ``files:`` line: ``  lineage:``, the version at four spaces,
each input two spaces deeper per hop, a ``problem:`` line two spaces
deeper than its input, then the verdict and its caveat at two spaces.

``verdict_lines`` picks one verdict, broken > not fully checked >
complete-but > unbroken, and the caveat line always follows. Verdict
lines are compared stripped here; the ``show`` test pins their indent.

``show`` still exits 0 whatever the walk finds. A version ``show``
cannot read (unreadable or newer) gets no lineage block.

Output is ``click.unstyle``d (except where the test looks for a raw
ESC); nothing here counts lines through ``combined_output``. Every
lineage line passes through ``clean_text(single_line=True)`` (criterion
9): a control character in a walked path prints as U+FFFD and a newline
as a space, so no line can be forged.

Expected red (test-first): ``llm_preserver.cli.show_lineage`` does not
exist (ModuleNotFoundError from the in-test import, a module the plan
creates), and today's ``show`` prints no ``lineage:`` block (AssertionError).
Pass 2: ``show`` of a version made from a produced input exits 1 today
(the pass-1 walker raises on the ``@`` target), so the two-hop test's
exit-0 assert fails (AssertionError).
"""

from pathlib import Path

import click
import pytest
from lineage_shapes import FIRST, SECOND, chain, hub_dir, set_hub_provenance
from migrate_shapes import Q4, Q4_REL
from pairing_shapes import MODEL_ID, Shelf
from produced_shapes import (
    OUTPUT_REL,
    PRODUCED_ID,
    admit_version,
    plant_newer_recipe,
    produced_shelf,
    read_recipe,
    rewrite_recipe,
    unlock,
    version_path,
)
from typer.testing import CliRunner

from llm_preserver.cli import app

CAVEAT = "(checked from records and sizes; run verify --repo on each id above to re-hash)"
ROOT_A = f"{MODEL_ID}/{Q4_REL}"
ROOT_B = "other/tiny-chat-GGUF/gguf/tiny-chat-Q6_K.gguf"


@pytest.fixture(autouse=True)
def _no_archive_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LLM_PRESERVER_ARCHIVE", raising=False)


@pytest.fixture
def arch(tmp_path: Path) -> Shelf:
    """The produced shelf with ``PRODUCED_ID`` v1 admitted from the hub Q4 file."""
    built = produced_shelf(tmp_path)
    admit_version(built, tmp_path)
    return built


def shown(root: Path, produced_id: str = PRODUCED_ID) -> list[str]:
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


# --- The verdict (criterion 6). ---


@pytest.mark.parametrize(
    ("tally", "verdict"),
    [
        pytest.param(
            {"steps": 3, "roots": {ROOT_A, ROOT_B}},
            "lineage: unbroken back to hub hashes (3 step(s), 2 hub root(s))",
            id="unbroken",
        ),
        pytest.param(
            {"steps": 2, "roots": {ROOT_A, ROOT_B}, "unverified_roots": {ROOT_B}},
            "lineage: complete, but 1 root file(s) are not hub-verified",
            id="complete-but-unverified",
        ),
        pytest.param(
            {"steps": 2, "roots": {ROOT_A}, "unchecked": 2},
            "lineage: not fully checked (2 step(s) need a newer reader)",
            id="not-fully-checked",
        ),
        pytest.param(
            {"steps": 2, "roots": {ROOT_A}, "problems": 3},
            "lineage: broken (3 problem(s))",
            id="broken",
        ),
        pytest.param(
            {
                "steps": 4,
                "roots": {ROOT_A, ROOT_B},
                "unverified_roots": {ROOT_A, ROOT_B},
                "unchecked": 1,
                "problems": 2,
            },
            "lineage: broken (2 problem(s))",
            id="broken-wins-over-all",
        ),
        pytest.param(
            {"steps": 3, "roots": {ROOT_A, ROOT_B}, "unverified_roots": {ROOT_A}, "unchecked": 1},
            "lineage: not fully checked (1 step(s) need a newer reader)",
            id="unchecked-wins-over-unverified",
        ),
    ],
)
def test_the_verdict_is_one_line_by_precedence_and_the_caveat_always_follows(
    tally: dict[str, object], verdict: str
) -> None:
    fields: dict[str, object] = {
        "steps": 0,
        "roots": set(),
        "unverified_roots": set(),
        "unchecked": 0,
        "problems": 0,
    }
    fields.update(tally)
    from llm_preserver.cli.show_lineage import verdict_lines
    from llm_preserver.produced.chain_nodes import LineageTally

    lines = verdict_lines(LineageTally(**fields))  # type: ignore[arg-type]

    assert [line.strip() for line in lines] == [verdict, CAVEAT], lines


# --- The block in show (criteria 1, 3, 6). ---


@pytest.mark.parametrize(
    ("provenance", "state", "verdict"),
    [
        pytest.param(
            "verified",
            "hub-verified",
            "  lineage: unbroken back to hub hashes (1 step(s), 1 hub root(s))",
            id="verified-root",
        ),
        pytest.param(
            "hashed-locally",
            "not hub-verified (hashed-locally)",
            "  lineage: complete, but 1 root file(s) are not hub-verified",
            id="hashed-locally-root",
        ),
    ],
)
def test_show_prints_the_lineage_block_after_the_recipe_and_before_files(
    arch: Shelf, provenance: str, state: str, verdict: str
) -> None:
    set_hub_provenance(arch.root, Q4_REL, provenance)

    lines = shown(arch.root)

    assert "  lineage:" in lines, lines
    start = lines.index("  lineage:")
    licenses = [i for i, line in enumerate(lines) if line.startswith("  input licenses")]
    assert licenses and licenses[0] < start, lines
    block = lines[start : start + 6]
    assert block[:2] == ["  lineage:", f"    {PRODUCED_ID} v1"], block
    assert block[2].startswith(f"      {MODEL_ID}  {Q4_REL}"), block
    assert block[2].rstrip().endswith(state), block
    if provenance == "verified":
        assert "not hub-verified" not in block[2], block
    assert block[3:] == [verdict, f"  {CAVEAT}", "  files:"], block


def test_show_prints_a_two_hop_lineage_one_level_deeper_per_hop(tmp_path: Path) -> None:
    built = produced_shelf(tmp_path)
    chain(built, tmp_path)
    set_hub_provenance(built.root, Q4_REL, "verified")

    lines = shown(built.root, SECOND)

    assert "  lineage:" in lines, lines
    start = lines.index("  lineage:")
    assert lines[start : start + 7] == [
        "  lineage:",
        f"    {SECOND} v1",
        f"      {FIRST} v1  {OUTPUT_REL}",
        f"        {MODEL_ID}  {Q4_REL}  hub-verified",
        "  lineage: unbroken back to hub hashes (2 step(s), 1 hub root(s))",
        f"  {CAVEAT}",
        "  files:",
    ], lines[start:]


def test_a_broken_chain_is_reported_and_show_still_exits_0(arch: Shelf) -> None:
    target = hub_dir(arch.root) / Q4_REL
    unlock(target)
    target.write_bytes(b"x" * 99)

    lines = shown(arch.root)

    problem = f"        problem: {Q4_REL} is 99 bytes on disk, the record says {len(Q4)}"
    assert problem in lines, lines
    assert "  lineage: broken (1 problem(s))" in lines, lines


def _unreadable(version_dir: Path) -> None:
    recipe = version_dir / "recipe" / "recipe.json"
    unlock(recipe)
    recipe.write_text("{not json", encoding="utf-8")


@pytest.mark.parametrize(
    "spoil",
    [pytest.param(_unreadable, id="unreadable"), pytest.param(plant_newer_recipe, id="newer")],
)
def test_a_version_show_cannot_read_gets_no_lineage_block(
    arch: Shelf, tmp_path: Path, spoil: object
) -> None:
    admit_version(arch, tmp_path, content=b"a second admission")
    spoil(version_path(arch.root, 1))  # type: ignore[operator]

    lines = shown(arch.root)

    assert not any("lineage" in line for line in section(lines, 1)), lines
    assert "  lineage:" in section(lines, 2), lines


def test_a_control_character_in_a_walked_path_is_scrubbed_from_the_lineage_block(
    arch: Shelf,
) -> None:
    (item,) = read_recipe(version_path(arch.root))["inputs"]
    item["file"]["target"] = f"{MODEL_ID}/gguf/\x1b[31mred\nforged line.gguf"
    rewrite_recipe(version_path(arch.root), inputs=[item])

    result = CliRunner().invoke(app, ["show", PRODUCED_ID, str(arch.root)])

    assert result.exit_code == 0, result.output
    raw = result.output.splitlines()  # not unstyled: an ESC must not survive to the terminal
    start = raw.index("  lineage:")
    block = raw[start : raw.index("  files:", start)]
    assert not any("\x1b" in line for line in block), block
    assert f"      {MODEL_ID}  gguf/\ufffd[31mred forged line.gguf" in block, block
    assert not any(line.startswith("forged line") for line in raw), raw
