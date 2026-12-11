"""``migrate`` keeps local derivatives in place — spec 0032, criteria 1/2/4.

An artifact with no ``source_repo`` refuses the whole run (spec 0017
open question 3) — except when its entry carries the JSON boolean
``local_derivative: true``. Then it belongs to its own record's
``hub_id``: it already sits in its record's directory, so nothing about
it moves and the run proceeds. The flag never moves a file, and any hub
artifact beside it migrates exactly as before.

The refusal cases that must survive (absent, ``false``, ``"true"``)
extend the existing refusal test in test_migrate_guards.py. The CLI
wiring and the end-to-end ``verify`` live in
test_cli_migrate_local_derivatives.py.

Expected red (test-first): ``plan_migration`` raises ``MigrateError``
("no recorded source_repo") on every archive below.
"""

from pathlib import Path

from local_derivative_shapes import (
    DERIVATIVE_FIELDS,
    EXL3,
    EXL3_CONFIG,
    EXL3_CONFIG_REL,
    EXL3_REL,
    FOREIGN_ID,
    artifact_json,
    as_written,
    mixed_derivative,
    standalone_derivative,
)
from migrate_shapes import (
    Q4,
    Q4_REL,
    Q8,
    Q8_REL,
    RENAME_DIR_ID,
    init_archive_dir,
    pure_rename_archive,
    tree_snapshot,
)

from llm_preserver.migrate import execute_migration, plan_migration
from llm_preserver.records import load_record


def test_a_standalone_local_derivative_plans_nothing_and_does_not_refuse(tmp_path: Path) -> None:
    # Criterion 1: the record's own hub_id is where the files belong,
    # and that is where they already are.
    root = init_archive_dir(tmp_path)
    standalone_derivative(root)

    plan = plan_migration(root)

    assert plan.units == []


def test_a_local_derivative_does_not_stop_other_directories_migrating(tmp_path: Path) -> None:
    # Criteria 1 and 2 for the standalone record: the run converts the
    # rest of the archive and leaves the derivative's directory —
    # record bytes included — exactly as it was.
    root = init_archive_dir(tmp_path)
    pure_rename_archive(root)
    local_dir = standalone_derivative(root)
    before = tree_snapshot(local_dir)

    execute_migration(root, plan_migration(root))

    assert tree_snapshot(local_dir) == before
    assert (root / "models" / FOREIGN_ID / Q4_REL).read_bytes() == Q4


def test_a_derivative_beside_a_foreign_quant_turns_a_rename_into_a_split(tmp_path: Path) -> None:
    # Criterion 4 at plan level: only the hub quant's files move, and
    # the directory is kept because the derivative stays in it.
    root = init_archive_dir(tmp_path)
    model_dir = mixed_derivative(root)

    plan = plan_migration(root)

    assert [unit.model_id for unit in plan.units] == [RENAME_DIR_ID]
    unit = plan.units[0]
    assert unit.kind == "split"
    assert [(move.repo_id, sorted(move.files)) for move in unit.moves] == [
        (FOREIGN_ID, sorted([Q4_REL, Q8_REL]))
    ]
    assert model_dir not in unit.removed_dirs


def test_the_derivative_stays_put_while_the_foreign_quant_moves_out(tmp_path: Path) -> None:
    # Criterion 4 on disk: the flag never moves a file, and the hub
    # artifact migrates exactly as it would without the derivative.
    root = init_archive_dir(tmp_path)
    model_dir = mixed_derivative(root)

    execute_migration(root, plan_migration(root))

    assert (model_dir / EXL3_REL).read_bytes() == EXL3
    assert (model_dir / EXL3_CONFIG_REL).read_bytes() == EXL3_CONFIG
    assert not (model_dir / Q4_REL).exists()
    target = root / "models" / FOREIGN_ID
    assert (target / Q4_REL).read_bytes() == Q4
    assert (target / Q8_REL).read_bytes() == Q8
    assert not (target / EXL3_REL).exists()


def test_each_record_lists_only_the_artifacts_left_in_its_directory(tmp_path: Path) -> None:
    root = init_archive_dir(tmp_path)
    mixed_derivative(root)

    execute_migration(root, plan_migration(root))

    source = load_record(root / "models" / RENAME_DIR_ID)
    assert source.hub_id == RENAME_DIR_ID
    assert [[f.path for f in a.files] for a in source.artifacts] == [[EXL3_REL, EXL3_CONFIG_REL]]
    target = load_record(root / "models" / FOREIGN_ID)
    assert [sorted(f.path for f in a.files) for a in target.artifacts] == [sorted([Q4_REL, Q8_REL])]


def test_the_derivative_entry_keeps_every_hand_written_field(tmp_path: Path) -> None:
    # Criterion 2: the rewritten source record carries the flag and
    # every field the schema does not name, value for value. Compared
    # as the record file's JSON, not through the model, so a field the
    # model would quietly drop on save still shows.
    root = init_archive_dir(tmp_path)
    model_dir = mixed_derivative(root)
    before = artifact_json(model_dir, 1)

    execute_migration(root, plan_migration(root))

    after = artifact_json(model_dir, 0)
    assert as_written(before, after) == before
    for key, value in DERIVATIVE_FIELDS.items():
        assert after[key] == value
    assert after["local_derivative"] is True
    assert after["source_repo"] is None
