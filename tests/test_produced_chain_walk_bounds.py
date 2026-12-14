"""Diamonds, cycles and bounds of the lineage walk (spec 0039 criteria 5, 6, 8; pass 3).

A version reached again in one tree (another path, or a second file of
it) prints ``(see above)``, is not expanded, and its edge checks still
run; only an expanded version is ``(see above)``. A version reached
while still being expanded is a ``cycle:`` problem plus its pin problem.

Expected red (pass 3): the pass-2 walker has no on-path stack and no
expanded set, so a diamond re-expands the shared subtree and a cycle
stops only at its pin problem. The failed-twice, memo, read-only and
no-hash tests pin pass-2 behavior pass 3 must keep.
"""

from collections.abc import Callable
from pathlib import Path

import pytest
from lineage_shapes import (
    FIRST,
    SECOND,
    THIRD,
    bounded_walk,
    chain,
    diamond,
    indexed_version,
    output_of,
    plant_cycle,
    produced_file,
    rendered,
    second_file_diamond,
    set_hub_provenance,
    walk,
)
from migrate_shapes import Q4_REL, sha256_hex
from pairing_shapes import MODEL_ID, Shelf
from produced_shapes import (
    INPUT_ARG,
    OUTPUT_REL,
    admit_version,
    plant_newer_recipe,
    produced_shelf,
    read_recipe,
    rewrite_recipe,
    unlock,
    version_path,
    version_snapshot,
)

OTHER_SHA = "0" * 64
WRONG_SIZE = 99
SECOND_REL = "gguf/tiny-chat-mine-second.gguf"
SECOND_OUTPUT = b"a second output"
HASHING = ("hashing", "supersede", "replace_resolve", "pull_plan", "pull_fetch")
"""``hashing.sha256_of``'s module and every module holding an early ``from``-import of it."""


@pytest.fixture
def arch(tmp_path: Path) -> Shelf:
    """``@acme/c`` v1 made from ``@acme/a`` v1 and ``@acme/b`` v1; ``@acme/b`` from ``@acme/a``."""
    built = produced_shelf(tmp_path)
    diamond(built, tmp_path)
    return built


def shape(node: object) -> tuple[str, int | None, str, bool]:
    """``(home, version, path, see_above)`` of one produced node."""
    return (node.home, node.version, node.path, node.see_above)  # type: ignore[attr-defined]


# --- (see above): a version expanded earlier in the same tree is not expanded again. ---


def test_a_version_reached_again_by_another_path_is_see_above_and_not_expanded(
    arch: Shelf,
) -> None:
    node, tally = walk(arch.root, 1, THIRD)

    direct, via_second = node.children  # type: ignore[attr-defined]
    assert shape(direct) == (FIRST, 1, OUTPUT_REL, False)
    assert [(c.kind, c.home) for c in direct.children] == [("hub", MODEL_ID)]
    assert shape(via_second) == (SECOND, 1, OUTPUT_REL, False)
    (again,) = via_second.children
    assert shape(again) == (FIRST, 1, OUTPUT_REL, True)
    assert (again.children, again.problems, again.unchecked) == ([], [], [])
    assert (tally.steps, tally.problems) == (4, 0)  # type: ignore[attr-defined]


def test_a_see_above_line_ends_with_see_above(arch: Shelf) -> None:
    lines = rendered(arch.root, 1, THIRD)

    assert lines[1:6] == [
        f"    {THIRD} v1",
        f"      {FIRST} v1  {OUTPUT_REL}",
        f"        {MODEL_ID}  {Q4_REL}  not hub-verified (unknown)",
        f"      {SECOND} v1  {OUTPUT_REL}",
        f"        {FIRST} v1  {OUTPUT_REL}  (see above)",
    ], lines


def test_a_see_above_edge_still_runs_its_own_checks(arch: Shelf) -> None:
    second_dir = version_path(arch.root, 1, SECOND)
    (pinned,) = read_recipe(second_dir)["inputs"]
    pinned["file"]["pin"] = OTHER_SHA
    second_sha = rewrite_recipe(second_dir, inputs=[pinned])
    third_dir = version_path(arch.root, 1, THIRD)
    inputs = read_recipe(third_dir)["inputs"]
    inputs[1]["version"]["pin"] = second_sha  # @acme/c still pins @acme/b consistently
    rewrite_recipe(third_dir, inputs=inputs)

    node, tally = walk(arch.root, 1, THIRD)

    direct, via_second = node.children  # type: ignore[attr-defined]
    assert direct.problems == []
    (again,) = via_second.children
    assert shape(again) == (FIRST, 1, OUTPUT_REL, True)
    assert again.problems == [
        f"the record holds SHA-256 {sha256_hex(output_of(FIRST))}, the recipe pins {OTHER_SHA}"
    ]
    assert again.children == []
    assert tally.problems == 1  # type: ignore[attr-defined]


def test_a_second_file_of_an_expanded_version_is_see_above_with_its_own_checks(
    tmp_path: Path,
) -> None:
    built = produced_shelf(tmp_path)
    second_file_diamond(built, tmp_path, SECOND_REL, SECOND_OUTPUT)
    tampered = version_path(built.root, 1, FIRST) / SECOND_REL
    unlock(tampered)
    tampered.write_bytes(b"x" * WRONG_SIZE)

    node, tally = walk(built.root, 1, SECOND)

    by_first_file, by_second_file = node.children  # type: ignore[attr-defined]
    assert shape(by_first_file) == (FIRST, 1, OUTPUT_REL, False)
    assert by_first_file.problems == []
    assert [(c.kind, c.home) for c in by_first_file.children] == [("hub", MODEL_ID)]
    assert shape(by_second_file) == (FIRST, 1, SECOND_REL, True)
    assert by_second_file.problems == [
        f"{tampered} is {WRONG_SIZE} bytes but its record says {len(SECOND_OUTPUT)}"
    ]
    assert by_second_file.children == []
    assert (tally.steps, tally.problems) == (3, 1)  # type: ignore[attr-defined]


def _wrong_size(root: Path) -> None:
    target = version_path(root, 1, FIRST) / OUTPUT_REL
    unlock(target)
    target.write_bytes(b"x" * WRONG_SIZE)


def _needs_newer_reader(root: Path) -> None:
    plant_newer_recipe(version_path(root, 1, FIRST))


@pytest.mark.parametrize(
    ("spoil", "counts"),
    [
        pytest.param(_wrong_size, (2, 0), id="failed"),
        pytest.param(_needs_newer_reader, (0, 2), id="needs-newer-reader"),
    ],
)
def test_a_version_reached_twice_but_never_expanded_prints_its_own_result_each_time(
    arch: Shelf, spoil: Callable[[Path], None], counts: tuple[int, int]
) -> None:
    spoil(arch.root)

    node, tally = walk(arch.root, 1, THIRD)

    direct, via_second = node.children  # type: ignore[attr-defined]
    (again,) = via_second.children
    for reached in (direct, again):
        assert shape(reached) == (FIRST, 1, OUTPUT_REL, False)
        assert reached.children == []
        assert reached.problems or reached.unchecked
    assert (again.problems, again.unchecked) == (direct.problems, direct.unchecked)
    assert (tally.problems, tally.unchecked) == counts  # type: ignore[attr-defined]
    assert not any("(see above)" in line for line in rendered(arch.root, 1, THIRD))


# --- Cycles (hand-edited recipes): a problem, never an endless walk. ---


@pytest.mark.parametrize(
    ("names", "via"),
    [
        pytest.param(FIRST, [], id="made-from-itself"),
        pytest.param(SECOND, [SECOND], id="two-version-cycle"),
    ],
)
def test_a_version_reached_while_still_being_expanded_is_a_cycle_problem(
    tmp_path: Path, names: str, via: list[str]
) -> None:
    built = produced_shelf(tmp_path)
    chain(built, tmp_path)
    before, after = plant_cycle(built.root, FIRST, names)

    node, tally = bounded_walk(built.root, 1, FIRST)

    for home in via:  # the intact steps between the shown version and the cycle
        (node,) = node.children  # type: ignore[attr-defined]
        assert (node.home, node.problems) == (home, [])  # type: ignore[attr-defined]
    (closing,) = node.children  # type: ignore[attr-defined]
    assert shape(closing) == (FIRST, 1, OUTPUT_REL, False)
    assert len(closing.problems) == 2, closing.problems
    assert set(closing.problems) == {
        f"cycle: {FIRST} v1 is already on this path",
        f"its version's recipe SHA-256 is {after}, the recipe pins {before}",
    }
    assert closing.children == []
    assert tally.problems == 2  # type: ignore[attr-defined]


# --- Bounds: memoized, read-only, no model file hashed. ---


def test_one_walker_checks_each_produced_version_once_across_versions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from llm_preserver.produced import chain_walk

    built = produced_shelf(tmp_path)
    chain(built, tmp_path, depth=1)
    for content in (b"b v1 bytes", b"b v2 bytes"):
        admit_version(built, tmp_path, content, produced_id=SECOND, inputs=[produced_file(FIRST)])
    checked: list[str] = []
    real = chain_walk.check_version

    def spy(*args: object, **kwargs: object) -> object:
        checked.append(str(args[1] if len(args) > 1 else kwargs["home"]))
        return real(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(chain_walk, "check_version", spy)
    walker = chain_walk.LineageWalker(built.root)
    for version in (1, 2):
        _, tally = walker.walk(indexed_version(built.root, version, SECOND))  # type: ignore[arg-type]
        assert (tally.steps, tally.problems) == (2, 0)

    assert sorted(checked) == sorted([f"{SECOND}/v1", f"{FIRST}/v1", f"{SECOND}/v2"])


def test_the_walk_writes_nothing_under_the_archive(tmp_path: Path) -> None:
    built = produced_shelf(tmp_path)
    chain(built, tmp_path)
    before = version_snapshot(built.root)

    walk(built.root, 1, SECOND)

    assert version_snapshot(built.root) == before


def test_the_walk_hashes_no_model_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    built = produced_shelf(tmp_path)
    chain(built, tmp_path)
    hashed: list[Path] = []

    def no_hash(path: Path, progress: object = None) -> str:
        hashed.append(path)
        return OTHER_SHA

    for module in HASHING:
        monkeypatch.setattr(f"llm_preserver.{module}.sha256_of", no_hash)
    payloads = {path: path.stat().st_mode for path in built.root.glob("models/**/*.gguf")}
    for path in payloads:
        path.chmod(0)  # any read of a model file's bytes now fails
    try:
        _, tally = walk(built.root, 1, SECOND)
    finally:
        for path, mode in payloads.items():
            path.chmod(mode)

    assert hashed == []
    assert (tally.steps, tally.problems, tally.roots) == (2, 0, {INPUT_ARG})  # type: ignore[attr-defined]


# --- Tally: every printed edge, each hub root once. ---


@pytest.mark.parametrize(
    ("provenance", "verdict"),
    [
        pytest.param("verified", "unbroken back to hub hashes (5 step(s), 1 hub root(s))", id="R"),
        pytest.param(None, "complete, but 1 root file(s) are not hub-verified", id="K"),
    ],
)
def test_the_tally_counts_every_printed_edge_and_each_hub_root_once(
    tmp_path: Path, provenance: str | None, verdict: str
) -> None:
    built = produced_shelf(tmp_path)
    diamond(built, tmp_path, INPUT_ARG)  # the hub Q4 file also directly under @acme/c
    set_hub_provenance(built.root, Q4_REL, provenance)

    node, tally = walk(built.root, 1, THIRD)

    assert [child.home for child in node.children] == [FIRST, SECOND, MODEL_ID]  # type: ignore[attr-defined]
    assert tally.steps == 5  # type: ignore[attr-defined]
    assert tally.roots == {INPUT_ARG}  # type: ignore[attr-defined]
    assert f"  lineage: {verdict}" in rendered(built.root, 1, THIRD)
