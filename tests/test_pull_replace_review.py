"""Spec 0027 review round: guards no earlier test failed without.

Each test pins one load-bearing line the review round could delete with
the whole suite still green; each was mutation-proved in a scratch
copy (the line removed, the test fails). Covered: a hub file named like
a dated copy is never the crashed run's leftover; ``needs_hash`` checks
the hub's size; dated names are taken casefolded; the move refuses a
target that vanished or became a symlink; a recovered-only plan asks
the every-weight question; recovery hashes when nobody has a hash; the
closing log line skips kept copies; recovered files are re-locked.
The CLI-level guards live in ``test_pull_replace_review_cli.py``
(300-line rule). ``tmp_path`` archives only.
"""

import logging
import os

import pytest
from replace_shapes import (
    COMMIT_A,
    COMMIT_B,
    TEMPLATE,
    TEMPLATE_DATED,
    TEMPLATE_REL,
    TEMPLATE_V2,
    TEMPLATE_V3,
    TOKENIZER,
    TOKENIZER_REL,
    V1,
    archived,
    do_pull,
    entries,
    hub_files,
    model_dir,
    pin_today,
    plan_for,
    sha,
)
from test_pull_replace_recovery import fail_once_moving_onto, fail_once_recording

import llm_preserver.hub as hub
from llm_preserver.archive import init_archive
from llm_preserver.file_locks import unlink_locked
from llm_preserver.records import load_record, save_record

TEMPLATE_V1 = V1[TEMPLATE][0]
# A hub file literally named like the template's dated copy, holding the
# template's old bytes; LFS, so a re-run can adopt it by hash.
DECOY = f"{TEMPLATE}.superseded-2026-11-20"
UPPER = "Tokenizer_Config.json"
UPPER_REL = f"hf-snapshot/{UPPER}"
UPPER_DATED = f"{UPPER_REL}.superseded-2026-11-20"


@pytest.fixture
def archive(tmp_path, fake_hub_factory, monkeypatch):
    pin_today(monkeypatch)
    return archived(tmp_path, fake_hub_factory)


def v2_client(fake_hub_factory):
    return fake_hub_factory(files=hub_files({TEMPLATE: TEMPLATE_V2}), commit=COMMIT_B)


def recorded_paths(archive_root):
    """Every recorded path, duplicates kept (``entries`` would fold them)."""
    record = load_record(model_dir(archive_root))
    return [entry.path for artifact in record.artifacts for entry in artifact.files]


def crashed_before_record(archive_root, client, monkeypatch, **kwargs):
    """Leave crash state (b): new bytes in place, dated copy unrecorded."""
    state = fail_once_recording(monkeypatch)
    with pytest.raises((hub.PullError, OSError)):
        do_pull(archive_root, client, **kwargs)
    assert not state["armed"], "the injected fault never fired"
    monkeypatch.undo()
    pin_today(monkeypatch)


# --- a hub file named like a dated copy is never the leftover -------------


def test_a_hub_file_named_like_a_dated_copy_is_not_recovered_as_the_old_copy(
    tmp_path, fake_hub_factory, monkeypatch
):
    pin_today(monkeypatch)
    root = archived(tmp_path, fake_hub_factory)
    # The decoy comes first, so it is already in place when the
    # template's move-in crashes; the old copy went to `.2`.
    files = [(DECOY, TEMPLATE_V1, True), *hub_files({TEMPLATE: TEMPLATE_V2})]
    state = fail_once_moving_onto(monkeypatch, model_dir(root) / TEMPLATE_REL)
    with pytest.raises(hub.PullError):
        do_pull(root, fake_hub_factory(files=files, commit=COMMIT_B), replace=[TEMPLATE])
    assert not state["armed"], "the injected fault never fired"
    monkeypatch.undo()
    pin_today(monkeypatch)

    do_pull(root, fake_hub_factory(files=files, commit=COMMIT_B), replace=[TEMPLATE])

    paths = recorded_paths(root)
    assert len(paths) == len(set(paths)), paths
    recorded = entries(root)
    kept = recorded[f"{TEMPLATE_DATED}.2"]
    assert kept.is_superseded and kept.superseded_from == TEMPLATE_REL
    assert kept.sha256 == sha(TEMPLATE_V1)
    assert not recorded[TEMPLATE_DATED].is_superseded  # the hub's own file
    # And the repo stays pullable: a plain re-pull finds nothing wrong.
    do_pull(root, fake_hub_factory(files=files, commit=COMMIT_B))


# --- needs_hash: a hashed file whose size changed too ---------------------


def test_a_hashed_file_whose_size_changed_is_recovered_after_a_crash_without_downloading(
    archive, fake_hub_factory, monkeypatch
):
    longer = b'{"tokenizer": "v2, and longer than v1"}'
    assert len(longer) != len(V1[TOKENIZER][0])
    client = fake_hub_factory(files=hub_files({TOKENIZER: longer}), commit=COMMIT_B)
    crashed_before_record(archive, client, monkeypatch, replace=[TOKENIZER])
    rerun = fake_hub_factory(files=hub_files({TOKENIZER: longer}), commit=COMMIT_B)

    do_pull(archive, rerun, replace=[TOKENIZER])

    assert rerun.download_calls == []
    assert entries(archive)[TOKENIZER_REL].sha256 == sha(longer)


# --- naming: "taken" is casefolded ----------------------------------------


def test_an_uppercase_basename_whose_dated_name_is_recorded_but_gone_gets_the_next_slot(
    tmp_path, fake_hub_factory, monkeypatch
):
    pin_today(monkeypatch)
    root = tmp_path / "archive"
    init_archive(root)

    def client(content, commit):
        return fake_hub_factory(files=hub_files(extra=[(UPPER, content, False)]), commit=commit)

    do_pull(root, client(TEMPLATE_V1, COMMIT_A))
    do_pull(root, client(TEMPLATE_V2, COMMIT_B), replace=[UPPER])
    unlink_locked(model_dir(root) / UPPER_DATED)  # recorded, missing on disk

    do_pull(root, client(TEMPLATE_V3, "c" * 40), replace=[UPPER])

    paths = recorded_paths(root)
    assert len(paths) == len(set(paths)), paths
    recorded = entries(root)
    assert recorded[UPPER_DATED].sha256 == sha(TEMPLATE_V1)
    assert recorded[f"{UPPER_DATED}.2"].sha256 == sha(TEMPLATE_V2)


# --- the move refuses a target that changed after planning ----------------


def tamper_on_first_download(client, tamper):
    """Run ``tamper()`` once, as the first download starts (after planning)."""
    real = client.download
    state = {"armed": True}

    def download(*args, **kwargs):
        if state["armed"]:
            state["armed"] = False
            tamper()
        return real(*args, **kwargs)

    client.download = download
    return state


def test_a_target_deleted_between_planning_and_the_move_is_an_integrity_stop(
    archive, fake_hub_factory
):
    client = v2_client(fake_hub_factory)
    target = model_dir(archive) / TEMPLATE_REL
    state = tamper_on_first_download(client, lambda: unlink_locked(target))

    with pytest.raises(hub.PullIntegrityError):
        do_pull(archive, client, replace=[TEMPLATE])

    assert not state["armed"], "the tamper never ran"
    assert not os.path.lexists(model_dir(archive) / TEMPLATE_DATED)


def test_a_target_swapped_for_a_symlink_is_refused_and_never_renamed_aside(
    archive, fake_hub_factory
):
    client = v2_client(fake_hub_factory)
    home = model_dir(archive)
    target = home / TEMPLATE_REL

    def swap():
        unlink_locked(target)
        target.symlink_to(TOKENIZER)  # in-tree, relative: hf-snapshot/tokenizer.json

    state = tamper_on_first_download(client, swap)

    with pytest.raises(hub.PullIntegrityError):
        do_pull(archive, client, replace=[TEMPLATE])

    assert not state["armed"], "the tamper never ran"
    assert target.is_symlink()
    assert not os.path.lexists(home / TEMPLATE_DATED)
    assert TEMPLATE_DATED not in entries(archive)


# --- the every-weight question on a recovered-only plan -------------------


def test_a_recovered_only_plan_covering_every_weight_still_asks_the_every_weight_question(
    tmp_path, fake_hub_factory, monkeypatch
):
    # The question needs more than one weight in the repo (spec 0003).
    second = [("model-2.safetensors", b"second weight bytes", True)]
    pin_today(monkeypatch)
    root = tmp_path / "archive"
    init_archive(root)
    do_pull(root, fake_hub_factory(files=hub_files(extra=second), commit=COMMIT_A))

    def v2():
        return fake_hub_factory(files=hub_files({TEMPLATE: TEMPLATE_V2}, second), commit=COMMIT_B)

    crashed_before_record(root, v2(), monkeypatch, replace=[TEMPLATE])
    rerun = v2()
    asked: list[str] = []

    def confirm(prompt):
        asked.append(prompt)
        return True

    do_pull(root, rerun, replace=[TEMPLATE], confirm=confirm)

    assert rerun.download_calls == []  # recovered only: nothing to fetch
    assert any(prompt.startswith("selection covers every weight file") for prompt in asked), asked


# --- recovery hashes when nobody has a hash -------------------------------


def test_recovery_hashes_the_new_bytes_when_neither_record_nor_hub_has_a_hash(
    archive, fake_hub_factory, monkeypatch
):
    crashed_before_record(archive, v2_client(fake_hub_factory), monkeypatch, replace=[TEMPLATE])
    # A v1-era entry: recorded with no hash at all.
    record = load_record(model_dir(archive))
    for artifact in record.artifacts:
        artifact.files = [
            entry.model_copy(update={"sha256": None}) if entry.path == TEMPLATE_REL else entry
            for entry in artifact.files
        ]
    save_record(record, model_dir(archive))
    assert entries(archive)[TEMPLATE_REL].sha256 is None

    plan = plan_for(archive, v2_client(fake_hub_factory), replace=[TEMPLATE])

    [new_entry] = [e for e in plan.recovered if e.path == TEMPLATE_REL]
    assert new_entry.sha256 == sha(TEMPLATE_V2)


# --- the closing log line --------------------------------------------------


def test_replacing_one_file_logs_one_pulled_file_not_counting_the_kept_copy(
    archive, fake_hub_factory, caplog
):
    caplog.set_level(logging.INFO, logger="llm_preserver")

    do_pull(archive, v2_client(fake_hub_factory), replace=[TEMPLATE])

    closing = [r.getMessage() for r in caplog.records if r.getMessage().startswith("pulled ")]
    assert len(closing) == 1, closing
    assert closing[0].startswith("pulled 1 file(s) from tencent/Hy4-flash into ")


# --- recovered files are re-locked ----------------------------------------


def test_recovered_files_left_writable_by_a_crash_are_relocked(
    archive, fake_hub_factory, monkeypatch
):
    crashed_before_record(archive, v2_client(fake_hub_factory), monkeypatch, replace=[TEMPLATE])
    home = model_dir(archive)
    # A crash before each file's chmod a-w leaves it writable.
    for rel in (TEMPLATE_REL, TEMPLATE_DATED):
        path = home / rel
        path.chmod(path.stat().st_mode | 0o200)

    do_pull(archive, v2_client(fake_hub_factory), replace=[TEMPLATE])

    for rel in (TEMPLATE_REL, TEMPLATE_DATED):
        assert (home / rel).stat().st_mode & 0o222 == 0, rel
    assert entries(archive)[TEMPLATE_DATED].is_superseded
