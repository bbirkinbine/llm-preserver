"""Spec 0027 criterion 11: a crash mid-replacement is finished by a re-run.

Two crash windows, each injected once and then re-run with the same
command:

(a) after the old copy is renamed aside, before the new file moves in —
    the target is absent and the dated copy is unrecorded;
(b) after the move, before the record is written — the target already
    holds the hub's bytes and the dated copy is unrecorded.

Either way ``verify`` must report the drift (incomplete or invalid, one
unrecorded file), the old bytes must survive, and the re-run must end
in exactly the state a run that never crashed reaches: the old copy
recorded once, never a second dated copy, and in (b) no re-download.

The move fault patches ``os.replace`` and ``os.rename`` for the one
call whose destination is the target, so it does not depend on which
of the two the transfer uses. ``tmp_path`` archives only.
"""

import datetime
import os

import pytest
from replace_shapes import (
    COMMIT_B,
    TEMPLATE,
    TEMPLATE_DATED,
    TEMPLATE_REL,
    TEMPLATE_V2,
    V1,
    archived,
    do_pull,
    entries,
    hub_files,
    model_dir,
    pin_today,
)

import llm_preserver.hub as hub
import llm_preserver.pull as pull

TEMPLATE_V1 = V1[TEMPLATE][0]


@pytest.fixture
def archive(tmp_path, fake_hub_factory, monkeypatch):
    pin_today(monkeypatch)
    return archived(tmp_path / "crashed", fake_hub_factory)


def v2_client(fake_hub_factory):
    return fake_hub_factory(files=hub_files({TEMPLATE: TEMPLATE_V2}), commit=COMMIT_B)


def snapshot(archive_root):
    """Comparable final state: every record entry and every payload byte."""
    root = model_dir(archive_root)
    recorded = sorted(
        (e.path, e.sha256, e.size, e.provenance, e.revision, e.superseded_from, e.superseded_on)
        for e in entries(archive_root).values()
    )
    on_disk = sorted(
        (str(p.relative_to(root)), p.read_bytes())
        for p in root.rglob("*")
        if p.is_file() and p.parent != root  # payload only, not root sidecars
    )
    return recorded, on_disk


@pytest.fixture
def uncrashed(tmp_path, fake_hub_factory, monkeypatch):
    """The state the same re-pull reaches when nothing goes wrong."""
    pin_today(monkeypatch)
    root = archived(tmp_path / "clean", fake_hub_factory)
    do_pull(root, v2_client(fake_hub_factory), replace=[TEMPLATE])
    return snapshot(root)


def fail_once_moving_onto(monkeypatch, target):
    """Make the first move whose destination is ``target`` raise OSError."""
    state = {"armed": True}
    for name in ("replace", "rename"):
        real = getattr(os, name)

        def faulty(src, dst, *args, _real=real, **kwargs):
            if state["armed"] and os.fspath(dst) == os.fspath(target):
                state["armed"] = False
                raise OSError("simulated crash moving the new file in")
            return _real(src, dst, *args, **kwargs)

        monkeypatch.setattr(os, name, faulty)
    return state


def fail_once_recording(monkeypatch):
    """Make the first record update in ``pull`` raise, after the moves."""
    state = {"armed": True}
    real = pull.update_record

    def faulty(*args, **kwargs):
        if state["armed"]:
            state["armed"] = False
            raise OSError("simulated crash before the record write")
        return real(*args, **kwargs)

    monkeypatch.setattr(pull, "update_record", faulty)
    return state


def verify_one(archive_root):
    from llm_preserver.verify import verify_archive

    [result] = verify_archive(archive_root).models
    return result


# --- (a) renamed aside, new file not yet in --------------------------------


def crash_before_move_in(archive_root, fake_hub_factory, monkeypatch):
    target = model_dir(archive_root) / TEMPLATE_REL
    state = fail_once_moving_onto(monkeypatch, target)
    with pytest.raises(hub.PullError):
        do_pull(archive_root, v2_client(fake_hub_factory), replace=[TEMPLATE])
    assert not state["armed"], "the injected fault never fired"


def test_a_crash_before_the_move_in_keeps_the_old_bytes_and_shows_in_verify(
    archive, fake_hub_factory, monkeypatch
):
    crash_before_move_in(archive, fake_hub_factory, monkeypatch)

    assert (model_dir(archive) / TEMPLATE_DATED).read_bytes() == TEMPLATE_V1
    result = verify_one(archive)
    assert result.state in {"incomplete", "invalid"}
    assert result.unrecorded == [TEMPLATE_DATED]


def test_a_rerun_after_a_crash_before_the_move_in_reaches_the_clean_state(
    archive, fake_hub_factory, monkeypatch, uncrashed
):
    crash_before_move_in(archive, fake_hub_factory, monkeypatch)
    monkeypatch.undo()
    pin_today(monkeypatch)

    do_pull(archive, v2_client(fake_hub_factory), replace=[TEMPLATE])

    assert snapshot(archive) == uncrashed
    superseded = [e for e in entries(archive).values() if e.is_superseded]
    assert [e.path for e in superseded] == [TEMPLATE_DATED]
    assert verify_one(archive).state == "valid"


def test_the_recovered_copy_keeps_the_date_of_the_crashed_run(
    archive, fake_hub_factory, monkeypatch
):
    crash_before_move_in(archive, fake_hub_factory, monkeypatch)
    monkeypatch.undo()
    pin_today(monkeypatch, datetime.date(2026, 11, 21))  # re-run the next day

    do_pull(archive, v2_client(fake_hub_factory), replace=[TEMPLATE])

    kept = entries(archive)[TEMPLATE_DATED]
    assert kept.superseded_on == datetime.date(2026, 11, 20)
    assert not (model_dir(archive) / f"{TEMPLATE_REL}.superseded-2026-11-21").exists()


# --- (b) moved in, record not yet written ---------------------------------


def crash_before_record(archive_root, fake_hub_factory, monkeypatch):
    state = fail_once_recording(monkeypatch)
    with pytest.raises((hub.PullError, OSError)):
        do_pull(archive_root, v2_client(fake_hub_factory), replace=[TEMPLATE])
    assert not state["armed"], "the injected fault never fired"


def test_a_crash_before_the_record_write_shows_in_verify(archive, fake_hub_factory, monkeypatch):
    crash_before_record(archive, fake_hub_factory, monkeypatch)

    assert (model_dir(archive) / TEMPLATE_DATED).read_bytes() == TEMPLATE_V1
    assert (model_dir(archive) / TEMPLATE_REL).read_bytes() == TEMPLATE_V2
    result = verify_one(archive)
    assert result.state in {"incomplete", "invalid"}
    assert result.unrecorded == [TEMPLATE_DATED]


def test_a_rerun_after_a_crash_before_the_record_records_without_downloading(
    archive, fake_hub_factory, monkeypatch, uncrashed
):
    crash_before_record(archive, fake_hub_factory, monkeypatch)
    rerun = v2_client(fake_hub_factory)

    do_pull(archive, rerun, replace=[TEMPLATE])

    assert rerun.download_calls == []
    # The new bytes were never renamed aside as if they were the old copy.
    assert not (model_dir(archive) / f"{TEMPLATE_DATED}.2").exists()
    assert snapshot(archive) == uncrashed
    assert verify_one(archive).state == "valid"
