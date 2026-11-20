"""Spec 0027 pass 3: what is on disk decides how a matched change is planned.

A re-run after a crashed replacement must finish it (criterion 11), so
planning classifies the archived target before planning anything:

- absent: recover an unrecorded dated copy of the *old* bytes if one is
  there, then download with nothing to keep (criterion 6 when none is);
- matches the record: a normal replacement (``test_pull_replace.py``);
- matches the hub: download nothing, record the target, recover the copy;
- matches neither: refuse and point at ``verify``.

Recovered entries go in ``PullPlan.recovered``, never ``adopted`` (the
0026 meter would otherwise credit them as reused bytes). Dated names
avoid every recorded path and every selection target; a hub file that
lands on a recorded superseded path is refused. ``tmp_path`` only.
"""

import datetime
import logging

import pytest
from replace_shapes import (
    COMMIT_A,
    ON,
    TEMPLATE,
    TEMPLATE_DATED,
    TEMPLATE_REL,
    TEMPLATE_V2,
    TOKENIZER,
    TOKENIZER_DATED,
    TOKENIZER_REL,
    TOKENIZER_V2,
    V1,
    archived,
    entries,
    force_write,
    hub_files,
    model_dir,
    pin_today,
    plan_for,
    sha,
)

import llm_preserver.hub as hub

COMMIT_B = "b" * 40
TEMPLATE_V1 = V1[TEMPLATE][0]
EARLIER = datetime.date(2026, 11, 19)
EARLIER_DATED = f"{TEMPLATE_REL}.superseded-2026-11-19"


@pytest.fixture
def archive(tmp_path, fake_hub_factory, monkeypatch):
    pin_today(monkeypatch)
    return archived(tmp_path, fake_hub_factory)


def changed(fake_hub_factory, files=None, extra=None):
    return fake_hub_factory(files=hub_files(files, extra), commit=COMMIT_B)


def template_client(fake_hub_factory, extra=None):
    return changed(fake_hub_factory, {TEMPLATE: TEMPLATE_V2}, extra)


def remove_target(archive_root, rel=TEMPLATE_REL):
    from llm_preserver.file_locks import unlink_locked

    unlink_locked(model_dir(archive_root) / rel)


def add_superseded_entry_to_record(archive_root):
    """Record an earlier same-day copy at the dated name (file not on disk)."""
    from llm_preserver.records import load_record, save_record

    record = load_record(model_dir(archive_root))
    artifact = record.artifacts[0]
    old = next(e for e in artifact.files if e.path == TEMPLATE_REL)
    artifact.files.append(
        old.model_copy(
            update={"path": TEMPLATE_DATED, "superseded_from": TEMPLATE_REL, "superseded_on": ON}
        )
    )
    save_record(record, model_dir(archive_root))


# --- absent ----------------------------------------------------------------


def test_a_missing_target_downloads_with_nothing_kept_and_says_so(
    archive, fake_hub_factory, caplog
):
    caplog.set_level(logging.INFO, logger="llm_preserver")
    remove_target(archive)

    plan = plan_for(archive, template_client(fake_hub_factory), replace=[TEMPLATE])

    [planned] = plan.to_download
    assert planned.target_rel == TEMPLATE_REL
    assert planned.superseded is None
    assert plan.recovered == []
    assert "no archived copy on disk to keep" in caplog.text


def test_a_missing_target_recovers_the_dated_copy_a_crash_left(archive, fake_hub_factory):
    old = entries(archive)[TEMPLATE_REL]
    remove_target(archive)
    (model_dir(archive) / EARLIER_DATED).write_bytes(TEMPLATE_V1)

    plan = plan_for(archive, template_client(fake_hub_factory), replace=[TEMPLATE])

    [planned] = plan.to_download
    assert planned.superseded is None  # nothing left at the target to move
    [kept] = plan.recovered
    assert kept.path == EARLIER_DATED
    assert kept.superseded_from == TEMPLATE_REL
    # The date in the name, not today's: the rename happened on the 19th.
    assert kept.superseded_on == EARLIER
    assert (kept.sha256, kept.size, kept.revision) == (old.sha256, old.size, COMMIT_A)
    assert plan.adopted == []


def test_a_dated_file_not_holding_the_old_bytes_is_not_recovered(archive, fake_hub_factory):
    remove_target(archive)
    (model_dir(archive) / EARLIER_DATED).write_bytes(b"something else entirely")

    plan = plan_for(archive, template_client(fake_hub_factory), replace=[TEMPLATE])

    assert plan.recovered == []
    [planned] = plan.to_download
    assert planned.superseded is None


# --- matches the hub ---------------------------------------------------------


def test_a_target_already_holding_the_hub_bytes_is_recorded_not_downloaded(
    archive, fake_hub_factory
):
    old = entries(archive)[TEMPLATE_REL]
    force_write(model_dir(archive) / TEMPLATE_REL, TEMPLATE_V2)
    (model_dir(archive) / TEMPLATE_DATED).write_bytes(TEMPLATE_V1)

    plan = plan_for(archive, template_client(fake_hub_factory), replace=[TEMPLATE])

    assert plan.to_download == []
    assert plan.adopted == []
    by_path = {entry.path: entry for entry in plan.recovered}
    assert set(by_path) == {TEMPLATE_REL, TEMPLATE_DATED}
    new = by_path[TEMPLATE_REL]
    assert not new.is_superseded
    assert (new.sha256, new.size) == (sha(TEMPLATE_V2), len(TEMPLATE_V2))
    assert (new.provenance, new.revision) == ("hashed-locally", COMMIT_B)
    kept = by_path[TEMPLATE_DATED]
    assert (kept.superseded_from, kept.superseded_on) == (TEMPLATE_REL, ON)
    assert (kept.sha256, kept.size, kept.revision) == (old.sha256, old.size, COMMIT_A)


def test_a_recovered_target_the_hub_hashes_is_recorded_verified(archive, fake_hub_factory):
    force_write(model_dir(archive) / TOKENIZER_REL, TOKENIZER_V2)
    (model_dir(archive) / TOKENIZER_DATED).write_bytes(V1[TOKENIZER][0])

    plan = plan_for(
        archive, changed(fake_hub_factory, {TOKENIZER: TOKENIZER_V2}), replace=[TOKENIZER]
    )

    new = next(entry for entry in plan.recovered if entry.path == TOKENIZER_REL)
    assert (new.sha256, new.provenance) == (sha(TOKENIZER_V2), "verified")


# --- matches neither -----------------------------------------------------------


def test_a_target_matching_neither_record_nor_hub_is_refused(archive, fake_hub_factory):
    target = model_dir(archive) / TEMPLATE_REL
    force_write(target, b"bytes from neither the record nor the hub")

    with pytest.raises(hub.PullIntegrityError) as excinfo:
        plan_for(archive, template_client(fake_hub_factory), replace=[TEMPLATE])

    assert "verify" in str(excinfo.value)
    # Not the replaceable carrier: offering --replace again would loop.
    assert not isinstance(excinfo.value, hub.PullReplaceableError)
    assert target.read_bytes() == b"bytes from neither the record nor the hub"


# --- dated names never collide -------------------------------------------


def test_the_dated_name_skips_a_selection_target_that_holds_it(archive, fake_hub_factory):
    # The upstream file sits *after* the template in the selection, so a
    # planner reserving only earlier targets would pick the taken name.
    extra = [(f"{TEMPLATE}.superseded-2026-11-20", b"upstream ships this name", False)]

    plan = plan_for(archive, template_client(fake_hub_factory, extra), replace=[TEMPLATE])

    replacement = next(p for p in plan.to_download if p.target_rel == TEMPLATE_REL)
    assert replacement.superseded is not None
    assert replacement.superseded.path == f"{TEMPLATE_DATED}.2"


def test_the_dated_name_skips_a_recorded_path_even_when_absent_on_disk(archive, fake_hub_factory):
    add_superseded_entry_to_record(archive)

    plan = plan_for(archive, template_client(fake_hub_factory), replace=[TEMPLATE])

    [planned] = plan.to_download
    assert planned.superseded is not None
    assert planned.superseded.path == f"{TEMPLATE_DATED}.2"


def test_a_hub_file_landing_on_a_recorded_superseded_path_is_refused(archive, fake_hub_factory):
    add_superseded_entry_to_record(archive)
    extra = [(f"{TEMPLATE}.superseded-2026-11-20", b"upstream ships this name", False)]

    with pytest.raises(hub.PullUserError):
        plan_for(archive, changed(fake_hub_factory, extra=extra))
