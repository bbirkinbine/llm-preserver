"""The lineage walk through produced inputs (spec 0039 criteria 1, 2, 4; pass 2).

A produced input (``@NS/NAME/vN/<path>``) is a ``produced`` node
(``home`` ``@NS/NAME``, ``version`` N, ``path`` the file) whose own
recipe inputs are its children, one hop deeper, until each branch ends
at a hub root. Each produced edge is checked as ``verify`` checks one
produced hop (``verify.produced_refs.check_produced_ref`` through
``produced.chain_inputs.check_produced_input``): a failed check is one
problem in ``verify``'s words without its ``input <target>:`` prefix,
and the walk does not descend below it. A version whose record or
recipe needs a newer reader is "not checked" (never a problem) and is
not descended either.

The breaks and their expected details live in
``lineage_shapes.PRODUCED_BREAKS`` (``@acme/b`` v1 made from ``@acme/a``
v1, ``@acme/a`` spoiled); ``test_produced_chain_walk_checks.py`` checks
each against ``verify_produced`` on the same break.

Expected red (test-first, pass 2): the pass-1 walker treats every input
as a hub input and splits its target as ``owner/repo/path``, which
raises ``ValueError`` ("a model-file target must start with
<owner>/<repo>/") on an ``@NS/NAME/vN/<path>`` target: the produced-edge
branch is the missing implementation.
"""

from collections.abc import Callable
from pathlib import Path

import pytest
from lineage_shapes import (
    FIRST,
    PRODUCED_BREAKS,
    SECOND,
    THIRD,
    WRONG_SIZE,
    chain,
    hub_dir,
    rendered,
    walk,
)
from migrate_shapes import Q4, Q4_REL
from pairing_shapes import MODEL_ID, Shelf
from produced_shapes import (
    INPUT_ARG,
    OUTPUT_REL,
    plant_newer_recipe,
    plant_newer_record,
    produced_shelf,
    unlock,
    version_path,
)


@pytest.fixture
def arch(tmp_path: Path) -> Shelf:
    """``@acme/b`` v1 made from ``@acme/a`` v1's output, made from the hub Q4 file."""
    built = produced_shelf(tmp_path)
    chain(built, tmp_path)
    return built


def first_dir(root: Path) -> Path:
    return version_path(root, 1, FIRST)


def shape(node: object) -> tuple[str, str, int | None, str]:
    """``(kind, home, version, path)`` of one node."""
    return (node.kind, node.home, node.version, node.path)  # type: ignore[attr-defined]


# --- Descent: a produced input carries its own inputs beneath it. ---


def test_a_produced_input_is_a_produced_node_with_its_own_inputs_beneath_it(arch: Shelf) -> None:
    node, tally = walk(arch.root, 1, SECOND)

    (made_from,) = node.children  # type: ignore[attr-defined]
    assert shape(made_from) == ("produced", FIRST, 1, OUTPUT_REL)
    assert (made_from.problems, made_from.unchecked) == ([], [])
    (root_file,) = made_from.children
    assert (root_file.kind, root_file.home, root_file.path) == ("hub", MODEL_ID, Q4_REL)
    assert (root_file.problems, root_file.children) == ([], [])
    assert (tally.steps, tally.roots, tally.problems, tally.unchecked) == (  # type: ignore[attr-defined]
        2,
        {INPUT_ARG},
        0,
        0,
    )


def test_the_walk_keeps_descending_through_every_produced_hop(tmp_path: Path) -> None:
    built = produced_shelf(tmp_path)
    chain(built, tmp_path, depth=3)

    node, tally = walk(built.root, 1, THIRD)

    path = []
    while node.children:  # type: ignore[attr-defined]
        (node,) = node.children  # type: ignore[attr-defined]
        path.append((node.kind, node.home))  # type: ignore[attr-defined]
    assert path == [("produced", SECOND), ("produced", FIRST), ("hub", MODEL_ID)]
    assert (tally.steps, tally.roots, tally.problems) == (3, {INPUT_ARG}, 0)  # type: ignore[attr-defined]


def test_a_failed_check_below_a_produced_input_is_reported_on_the_input_it_names(
    arch: Shelf,
) -> None:
    target = hub_dir(arch.root) / Q4_REL
    unlock(target)
    target.write_bytes(b"x" * WRONG_SIZE)

    node, tally = walk(arch.root, 1, SECOND)

    (made_from,) = node.children  # type: ignore[attr-defined]
    assert made_from.problems == []
    (root_file,) = made_from.children
    assert root_file.problems == [
        f"{Q4_REL} is {WRONG_SIZE} bytes on disk, the record says {len(Q4)}"
    ]
    assert tally.problems == 1  # type: ignore[attr-defined]


# --- Produced-edge problems: verify's words, and no descent. ---


@pytest.mark.parametrize("breaks", PRODUCED_BREAKS)
def test_a_failed_produced_check_is_one_problem_in_verifys_words_and_is_not_descended(
    arch: Shelf, breaks: Callable[[Path], str]
) -> None:
    detail = breaks(arch.root)

    node, tally = walk(arch.root, 1, SECOND)

    (made_from,) = node.children  # type: ignore[attr-defined]
    assert shape(made_from) == ("produced", FIRST, 1, OUTPUT_REL)
    assert made_from.problems == [detail], made_from.problems
    assert (made_from.children, made_from.unchecked) == ([], [])
    assert (tally.problems, tally.steps, tally.roots) == (1, 1, set())  # type: ignore[attr-defined]


# --- A version needing a newer reader: not checked, not descended. ---


@pytest.mark.parametrize(
    "spoil",
    [
        pytest.param(plant_newer_recipe, id="newer-recipe"),
        pytest.param(plant_newer_record, id="newer-record"),
    ],
)
def test_an_input_whose_version_needs_a_newer_reader_is_not_checked_and_not_descended(
    arch: Shelf, spoil: Callable[[Path], None]
) -> None:
    spoil(first_dir(arch.root))

    node, tally = walk(arch.root, 1, SECOND)

    (made_from,) = node.children  # type: ignore[attr-defined]
    assert shape(made_from) == ("produced", FIRST, 1, OUTPUT_REL)
    (reason,) = made_from.unchecked
    assert reason.startswith("its version needs a newer reader"), reason
    assert (made_from.problems, made_from.children) == ([], [])
    assert (tally.unchecked, tally.problems) == (1, 0)  # type: ignore[attr-defined]


def test_a_newer_input_prints_not_checked_and_the_verdict_says_not_fully_checked(
    arch: Shelf,
) -> None:
    plant_newer_recipe(first_dir(arch.root))

    lines = rendered(arch.root, 1, SECOND)

    assert lines[2] == f"      {FIRST} v1  {OUTPUT_REL}", lines
    assert lines[3].startswith("        not checked: its version needs a newer reader"), lines
    assert "  lineage: not fully checked (1 step(s) need a newer reader)" in lines, lines
    assert not any("problem:" in line for line in lines), lines
