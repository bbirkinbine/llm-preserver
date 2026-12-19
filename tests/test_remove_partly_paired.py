"""``remove`` stops before deleting a shard a pairing leaves out (spec 0042 criteria 10-12).

An archived shard of a partly paired set may be one the setup needs, so
``plan_removal`` raises ``PartlyPairedError`` (a ``RemoveUserError``, the
CLI's exit 2) unless ``allow_partly_paired`` is given. The check runs last
and the override covers nothing else. Files a pairing names are guarded in
``test_remove_pairings.py``; ``--version`` with the flag is refused in
``test_cli_remove_produced.py``.
"""

import os
import re
from collections.abc import Callable
from pathlib import Path

import click
import pytest
from coverage_shapes import gguf_set, gguf_shard, index_file, named_files, shard_name
from migrate_shapes import build_directory, tree_snapshot
from pairing_shapes import Shelf, supersede
from partly_paired_shapes import (
    BIG_ID,
    TABLES_ID,
    big,
    pair_most,
    run,
    sharded_shelf,
    tables,
)
from produced_shapes import admit_version

from llm_preserver.remove import RemoveError, RemoveUserError, plan_removal
from llm_preserver.remove.pairing_guard import PairedFilesError
from llm_preserver.remove.recipe_guard import RecipePinnedError

FLAG = "--allow-partly-paired"
DOUBLE_ID = "acme/double"
PAST_THE_TOTAL = big(12)
UNPAIRED_SET = gguf_set("gguf/Q4/big-Q4", 2, [1, 2])


@pytest.fixture
def arch(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Shelf:
    monkeypatch.delenv("LLM_PRESERVER_ARCHIVE", raising=False)
    return sharded_shelf(tmp_path, {PAST_THE_TOTAL: gguf_shard(12, 9), **UNPAIRED_SET})


def guard_error() -> type[Exception]:
    from llm_preserver.remove.partly_paired_guard import PartlyPairedError

    return PartlyPairedError


def names(text: str, pairing_id: str) -> bool:
    """Whether ``text`` names this pairing and not only its ``-2`` sibling."""
    return re.search(rf"{re.escape(pairing_id)}(?![-\w])", text) is not None


def remove_shard_eight(arch: Shelf, *extra: str) -> tuple[int, str]:
    result, out = run("remove", BIG_ID, str(arch.root), "--include", big(8), *extra)
    return result.exit_code, out


# --- It refuses. ---


def test_an_archived_shard_is_refused_naming_every_pairing_that_leaves_it_out(
    arch: Shelf,
) -> None:
    ids = [pair_most(arch, note="first"), pair_most(arch, note="second")]

    with pytest.raises(guard_error()) as info:
        plan_removal(arch.root, BIG_ID, [big(8)])

    assert isinstance(info.value, RemoveUserError)
    assert all(names(str(info.value), pairing_id) for pairing_id in ids), str(info.value)


def test_a_companion_models_shard_is_refused_too(arch: Shelf) -> None:
    files = [f"{big(1)}:primary", f"{TABLES_ID}/{tables(4)}:other"]
    pairing_id = pair_most(arch, files=files)

    with pytest.raises(guard_error()) as info:
        plan_removal(arch.root, TABLES_ID, [tables(5)])

    assert names(str(info.value), pairing_id)


def test_an_old_copy_of_it_is_refused_while_the_pairing_pins_the_old_files(arch: Shelf) -> None:
    """After ``pull --replace`` of the set, only the old shard 8 matches the paired bytes."""
    pairing_id = pair_most(arch)
    kept = [supersede(arch.root, BIG_ID, big(n), b"requantized %d" % n) for n in range(1, 10)]

    with pytest.raises(guard_error()) as info:
        plan_removal(arch.root, BIG_ID, [kept[7]])

    assert names(str(info.value), pairing_id)
    assert kept[7] in str(info.value)
    plan = plan_removal(arch.root, BIG_ID, [kept[7]], allow_partly_paired=True)
    assert [planned.path for planned in plan.files] == [kept[7]]


def test_an_old_copy_of_it_is_removable_when_the_pairing_pins_the_new_files(arch: Shelf) -> None:
    kept = [supersede(arch.root, BIG_ID, big(n), b"requantized %d" % n) for n in range(1, 10)]
    pair_most(arch)

    plan = plan_removal(arch.root, BIG_ID, [kept[7]])

    assert [planned.path for planned in plan.files] == [kept[7]]


def test_the_old_copy_is_still_refused_after_the_new_one_was_removed(arch: Shelf) -> None:
    pair_most(arch)
    kept = [supersede(arch.root, BIG_ID, big(n), b"requantized %d" % n) for n in range(1, 10)]
    assert remove_shard_eight(arch, FLAG, "--yes")[0] == 0

    with pytest.raises(guard_error()):
        plan_removal(arch.root, BIG_ID, [kept[7]])


def test_one_replaced_set_does_not_guard_another_sets_old_copy(arch: Shelf) -> None:
    q4 = [shard_name("gguf/Q4/big-Q4", n, 2) for n in (1, 2)]
    pair_most(arch, files=[f"{big(1)}:primary", f"{q4[0]}:other"])
    supersede(arch.root, BIG_ID, big(1), b"requantized")
    kept = supersede(arch.root, BIG_ID, q4[1], b"requantized too")

    assert plan_removal(arch.root, BIG_ID, [kept]).files[0].path == kept


@pytest.mark.parametrize("deleted", [0, 1])
def test_either_file_carrying_one_left_out_number_is_refused(arch: Shelf, deleted: int) -> None:
    carry = ["hf/model-00001-of-00002.safetensors", "hf/model-00001-of-00003.safetensors"]
    named = "hf/model-00002-of-00002.safetensors"
    build_directory(arch.root, DOUBLE_ID, [("gguf", DOUBLE_ID, named_files([*carry, named]))])
    pair_most(arch, model_id=DOUBLE_ID, files=[f"{named}:primary"])

    with pytest.raises(guard_error()) as info:
        plan_removal(arch.root, DOUBLE_ID, [carry[deleted]])

    assert carry[deleted] in str(info.value)


def test_a_shard_two_indexes_name_is_reported_once(arch: Shelf) -> None:
    files = named_files(["hf/a.safetensors", "hf/b.safetensors"])
    for index in ("hf/model.safetensors.index.json", "hf/model.fp16.safetensors.index.json"):
        files[index] = index_file(["a.safetensors", "b.safetensors"])
    build_directory(arch.root, DOUBLE_ID, [("gguf", DOUBLE_ID, files)])
    pair_most(arch, model_id=DOUBLE_ID, files=["hf/a.safetensors:primary"])

    with pytest.raises(guard_error()) as info:
        plan_removal(arch.root, DOUBLE_ID, ["hf/b.safetensors"])

    assert [found.paths for found in info.value.left_out] == [("hf/b.safetensors",)]  # type: ignore[attr-defined]


def test_yes_does_not_override_it_and_the_refusal_names_what_does(arch: Shelf) -> None:
    pairing_id = pair_most(arch)
    before = tree_snapshot(arch.root)

    code, out = remove_shard_eight(arch, "--yes")

    assert code == 2, out
    assert names(out, pairing_id)
    assert big(8) in out
    assert FLAG in out
    assert "removing 1 file" not in out  # refused before the preview
    assert tree_snapshot(arch.root) == before


# --- The flag. ---


def test_the_flags_preview_names_the_pairing_and_still_asks(arch: Shelf) -> None:
    pairing_id = pair_most(arch)
    before = tree_snapshot(arch.root)

    code, out = remove_shard_eight(arch, FLAG)

    assert "removing 1 file" in out, out
    assert names(out, pairing_id)
    assert (code, "pass --yes" in out) == (2, True)
    assert tree_snapshot(arch.root) == before


def test_the_flag_with_yes_removes_that_shard_alone(arch: Shelf) -> None:
    pair_most(arch)
    model_dir = arch.root / "models" / BIG_ID
    shards = set(model_dir.glob("gguf/Q8/*.gguf"))

    code, out = remove_shard_eight(arch, FLAG, "--yes")

    assert code == 0, out
    assert shards - set(model_dir.glob("gguf/Q8/*.gguf")) == {model_dir / big(8)}


def test_the_flag_changes_nothing_when_no_pairing_leaves_the_file_out(arch: Shelf) -> None:
    pair_most(arch)
    argv = ("remove", BIG_ID, str(arch.root), "--include", "gguf/Q4/*")

    with_flag, without = run(*argv, FLAG), run(*argv)

    assert "removing 2 files" in without[1]
    assert (with_flag[0].exit_code, with_flag[1]) == (without[0].exit_code, without[1])


def test_the_re_run_line_after_ctrl_c_carries_the_flag(
    arch: Shelf, monkeypatch: pytest.MonkeyPatch
) -> None:
    pair_most(arch)

    def interrupt(*args: object, **kwargs: object) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr(os, "unlink", interrupt)
    monkeypatch.setattr(os, "remove", interrupt)

    result, out = run("remove", BIG_ID, str(arch.root), "--include", big(8), FLAG, "--yes")

    assert result.exit_code == 130, out
    final_line = click.unstyle(result.stdout).rstrip().splitlines()[-1]
    assert f"--include {big(8)}" in final_line
    assert FLAG in final_line
    assert "--yes" not in final_line


def _name_shard_one(arch: Shelf, tmp_path: Path) -> list[str]:
    return [big(1), big(8)]


def _damage_a_pairing(arch: Shelf, tmp_path: Path) -> list[str]:
    bad = arch.root / "pairings" / TABLES_ID / "2026-01-05-llama.cpp"
    bad.mkdir(parents=True)
    (bad / "pairing.json").write_text("{not json", encoding="utf-8")
    return [big(8)]


def _pin_shard_eight(arch: Shelf, tmp_path: Path) -> list[str]:
    admit_version(arch, tmp_path, inputs=[f"{BIG_ID}/{big(8)}"])
    return [big(8)]


@pytest.mark.parametrize("allow", [False, True], ids=["without-the-flag", "with-the-flag"])
@pytest.mark.parametrize(
    ("arrange", "first"),
    [
        (_name_shard_one, PairedFilesError),
        (_damage_a_pairing, RemoveError),
        (_pin_shard_eight, RecipePinnedError),
    ],
    ids=["a-file-a-pairing-names", "a-pairing-it-cannot-read", "a-file-a-recipe-pins"],
)
def test_every_other_refusal_comes_first_and_the_flag_does_not_lift_it(
    arch: Shelf,
    tmp_path: Path,
    arrange: Callable[[Shelf, Path], list[str]],
    first: type[Exception],
    allow: bool,
) -> None:
    pair_most(arch)
    include = arrange(arch, tmp_path)
    guard = guard_error()

    with pytest.raises((RemoveError, RemoveUserError)) as info:
        plan_removal(arch.root, BIG_ID, include, allow_partly_paired=allow)

    assert isinstance(info.value, first)
    assert not isinstance(info.value, guard)


# --- Current behavior the guard must keep (passes before and after). ---


@pytest.mark.parametrize(
    "target",
    [f"{big(8)}.superseded-2026-11-20", PAST_THE_TOTAL, shard_name("gguf/Q4/big-Q4", 2, 2)],
    ids=["superseded-copy-of-it", "file-past-the-total", "set-no-pairing-names"],
)
def test_a_file_that_is_no_unnamed_shard_of_a_partly_paired_set_is_still_removable(
    arch: Shelf, target: str
) -> None:
    pair_most(arch)
    assert supersede(arch.root, BIG_ID, big(8), b"shard 8, requantized").endswith("-11-20")

    plan = plan_removal(arch.root, BIG_ID, [target])

    assert [planned.path for planned in plan.files] == [target]


def test_a_file_on_disk_under_a_shards_name_but_not_in_the_record_is_still_removable(
    arch: Shelf,
) -> None:
    """Such a stray is what an interrupted ``--include`` removal leaves behind."""
    pair_most(arch)
    stray = arch.root / "models" / TABLES_ID / tables(2)
    stray.write_bytes(b"left over")

    plan = plan_removal(arch.root, TABLES_ID, [tables(2)])

    assert [(planned.path, planned.unrecorded) for planned in plan.files] == [(tables(2), True)]
