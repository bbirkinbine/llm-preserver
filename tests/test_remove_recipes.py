"""``remove`` keeps recipes whole (spec 0036 criterion 20).

A hub model file a produced version's recipe pins, by (model, path) or
by (model, SHA-256) as the pairing guard matches, is never removed:
``plan_removal`` refuses with a ``RemoveUserError`` (the CLI's exit 2)
naming each pinning version as ``@NAMESPACE/NAME v<N>``, for a pattern
removal and a whole-model removal alike. A version this tool cannot
read (an unreadable or newer recipe) makes ``remove`` fail closed with
a ``RemoveError`` (exit 1) naming it: no file can then be proven
unpinned.

A produced version is removed whole. API pinned here (planned module
``llm_preserver.remove.produced``):
``plan_version_removal(root, produced_id, version) -> RemovePlan``,
which ``execute_removal(root, plan)`` carries out: the version's
directory (record, recipe, files) goes, other versions stay byte for
byte, and the empty ``@NAMESPACE/NAME`` and ``@NAMESPACE`` directories
above the last version go too. A version another version's recipe pins
is refused with a ``RemoveUserError`` naming the pinning version. Flag
rules (``--version``, patterns on an ``@`` id) are CLI behavior and live
in ``test_cli_remove_produced.py``.

Expected red (test-first): ``plan_removal`` does not consult recipes
(behavior-level: DID NOT RAISE), and ``llm_preserver.remove.produced``
does not exist (ModuleNotFoundError naming the planned module).
"""

from pathlib import Path

import pytest
from migrate_shapes import Q4_REL, Q8_REL, tree_snapshot
from pairing_shapes import COMPANION_ID, COMPANION_REL, MMPROJ_REL, MODEL_ID, Shelf, supersede
from produced_shapes import (
    OUTPUT_REL,
    PRODUCED_ID,
    admit_version,
    plant_newer_recipe,
    produced_home,
    produced_shelf,
    unlock,
    version_path,
    version_snapshot,
)

from llm_preserver.remove import (
    RemoveError,
    RemovePlan,
    RemoveUserError,
    execute_removal,
    plan_removal,
)

OTHER_ID = "@acme/tiny-chat-q2"
"""A second id in the same namespace."""
LABEL = f"{PRODUCED_ID} v1"
"""How a refusal names the version that pins a file."""


@pytest.fixture
def arch(tmp_path: Path) -> Shelf:
    """The shelf plus ``PRODUCED_ID`` v1, whose recipe pins ``MODEL_ID``'s Q4."""
    built = produced_shelf(tmp_path)
    admit_version(built, tmp_path)
    return built


def plan_version(root: Path, produced_id: str = PRODUCED_ID, version: int = 1) -> RemovePlan:
    from llm_preserver.remove.produced import plan_version_removal

    plan: RemovePlan = plan_version_removal(root, produced_id, version)
    return plan


def remove_version(root: Path, produced_id: str = PRODUCED_ID, version: int = 1) -> None:
    execute_removal(root, plan_version(root, produced_id, version))


def break_recipe(root: Path, kind: str, produced_id: str = PRODUCED_ID) -> None:
    """Make a version's recipe one this tool cannot read: garbage, or a newer schema."""
    if kind == "newer":
        plant_newer_recipe(version_path(root, 1, produced_id))
        return
    target = version_path(root, 1, produced_id) / "recipe" / "recipe.json"
    unlock(target)
    target.write_text("{not json", encoding="utf-8")


# --- Hub files a recipe pins. ---


@pytest.mark.parametrize("include", [None, [Q4_REL]], ids=["whole-model", "pattern"])
def test_removing_a_hub_file_a_recipe_pins_is_refused_naming_the_version(
    arch: Shelf, include: list[str] | None
) -> None:
    with pytest.raises(RemoveUserError) as info:
        plan_removal(arch.root, MODEL_ID, include)

    assert LABEL in str(info.value)


@pytest.mark.parametrize(
    "pattern",
    [f"{Q4_REL}.superseded-*", Q4_REL],
    ids=["superseded-copy-matched-by-sha", "replaced-file-matched-by-path"],
)
def test_after_a_replace_both_the_old_copy_and_the_path_stay_pinned(
    arch: Shelf, pattern: str
) -> None:
    # The recipe pins Q4_REL's old bytes. After pull --replace the old
    # bytes sit at a dated path (same SHA-256) and Q4_REL holds new bytes
    # (same path): each is pinned, by one of the two keys.
    supersede(arch.root, MODEL_ID, Q4_REL, b"q4 weight bytes, requantized")

    with pytest.raises(RemoveUserError) as info:
        plan_removal(arch.root, MODEL_ID, [pattern])

    assert LABEL in str(info.value)


@pytest.mark.parametrize("kind", ["unreadable", "newer"])
@pytest.mark.parametrize("target", ["hub-file", "version"])
def test_a_recipe_this_tool_cannot_read_fails_remove_closed_naming_it(
    arch: Shelf, tmp_path: Path, kind: str, target: str
) -> None:
    # Neither target is pinned by anything, so only "cannot prove it is
    # unpinned" explains a refusal.
    admit_version(arch, tmp_path, content=b"a q2 made the same way", produced_id=OTHER_ID)
    break_recipe(arch.root, kind)
    before = tree_snapshot(arch.root)

    with pytest.raises(RemoveError) as info:
        if target == "hub-file":
            plan_removal(arch.root, MODEL_ID, [MMPROJ_REL])
        else:
            plan_version(arch.root, OTHER_ID)

    assert LABEL in str(info.value)
    assert tree_snapshot(arch.root) == before


# --- Current behavior the guard must keep (passes before and after). ---


@pytest.mark.parametrize(
    ("model_id", "include", "planned"),
    [
        (MODEL_ID, [MMPROJ_REL], {MMPROJ_REL}),
        (COMPANION_ID, None, {Q8_REL, COMPANION_REL}),
    ],
    ids=["unpinned-file-of-a-pinned-model", "unpinned-model"],
)
def test_hub_files_no_recipe_pins_are_still_removable(
    arch: Shelf, model_id: str, include: list[str] | None, planned: set[str]
) -> None:
    plan = plan_removal(arch.root, model_id, include)

    assert {entry.path for entry in plan.files} == planned


# --- Removing a produced version whole. ---


def test_removing_a_version_deletes_it_whole_and_leaves_other_versions_untouched(
    arch: Shelf, tmp_path: Path
) -> None:
    admit_version(arch, tmp_path, content=b"a second q4, requantized")
    kept = version_snapshot(version_path(arch.root, 2))

    remove_version(arch.root, version=1)

    assert not version_path(arch.root, 1).exists()
    assert version_snapshot(version_path(arch.root, 2)) == kept


def test_removing_the_last_version_removes_the_empty_id_and_namespace_dirs(arch: Shelf) -> None:
    remove_version(arch.root)

    assert not produced_home(arch.root).exists()
    assert not produced_home(arch.root).parent.exists()
    assert (arch.root / "models" / MODEL_ID / Q4_REL).is_file()


def test_removing_the_last_version_keeps_a_namespace_another_id_still_uses(
    arch: Shelf, tmp_path: Path
) -> None:
    admit_version(arch, tmp_path, content=b"a q2 made the same way", produced_id=OTHER_ID)
    kept = version_snapshot(version_path(arch.root, 1, OTHER_ID))

    remove_version(arch.root)

    assert not produced_home(arch.root).exists()
    assert version_snapshot(version_path(arch.root, 1, OTHER_ID)) == kept


# --- A version another recipe pins. ---

FIRST = "@me/a"
SECOND = "@me/b"


@pytest.fixture
def chain(arch: Shelf, tmp_path: Path) -> Shelf:
    """``@me/a`` v1, and ``@me/b`` v1 made from ``@me/a`` v1's output."""
    admit_version(arch, tmp_path, content=b"a", produced_id=FIRST)
    admit_version(
        arch,
        tmp_path,
        content=b"bytes made from a",
        produced_id=SECOND,
        inputs=[f"{FIRST}/v1/{OUTPUT_REL}"],
    )
    return arch


def test_a_version_another_recipe_pins_is_refused_naming_the_pinning_version(
    chain: Shelf,
) -> None:
    before = tree_snapshot(chain.root)

    with pytest.raises(RemoveUserError) as info:
        plan_version(chain.root, FIRST)

    assert f"{SECOND} v1" in str(info.value)
    assert tree_snapshot(chain.root) == before


def test_a_pinned_version_is_removable_once_the_version_pinning_it_is_gone(
    chain: Shelf,
) -> None:
    remove_version(chain.root, SECOND)

    remove_version(chain.root, FIRST)

    assert not (chain.root / "models" / "@me").exists()
