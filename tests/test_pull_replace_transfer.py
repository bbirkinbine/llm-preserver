"""Spec 0027 pass 4: a replacement moves the old copy aside, then records both.

End to end through ``pull_model`` with the fake hub (criteria 5, 6, 9):
the archived file is renamed to its dated name and stays locked, the new
bytes take the target, and the record, manifest and ``verify`` all see
both. A same-day second replacement takes the ``.2`` slot. Something
appearing at the dated name between planning and the move is refused,
never overwritten. ``tmp_path`` archives only.
"""

import pytest
from replace_shapes import (
    COMMIT_A,
    COMMIT_B,
    ON,
    TEMPLATE,
    TEMPLATE_DATED,
    TEMPLATE_REL,
    TEMPLATE_V2,
    TEMPLATE_V3,
    V1,
    archived,
    do_pull,
    entries,
    hub_files,
    model_dir,
    pin_today,
    sha,
)

import llm_preserver.hub as hub

TEMPLATE_V1 = V1[TEMPLATE][0]


@pytest.fixture
def archive(tmp_path, fake_hub_factory, monkeypatch):
    pin_today(monkeypatch)
    return archived(tmp_path, fake_hub_factory)


def repull(archive_root, fake_hub_factory, content, commit=COMMIT_B, **kwargs):
    client = fake_hub_factory(files=hub_files({TEMPLATE: content}), commit=commit)
    kwargs.setdefault("replace", [TEMPLATE])
    do_pull(archive_root, client, **kwargs)
    return client


def test_the_old_copy_moves_to_its_dated_name_and_stays_locked(archive, fake_hub_factory):
    repull(archive, fake_hub_factory, TEMPLATE_V2)

    kept = model_dir(archive) / TEMPLATE_DATED
    assert kept.read_bytes() == TEMPLATE_V1
    assert kept.stat().st_mode & 0o222 == 0
    target = model_dir(archive) / TEMPLATE_REL
    assert target.read_bytes() == TEMPLATE_V2
    assert target.stat().st_mode & 0o222 == 0


def test_the_record_lists_the_new_file_and_the_superseded_copy(archive, fake_hub_factory):
    old = entries(archive)[TEMPLATE_REL]
    repull(archive, fake_hub_factory, TEMPLATE_V2)

    files = entries(archive)
    new = files[TEMPLATE_REL]
    assert not new.is_superseded
    assert (new.sha256, new.size, new.revision) == (sha(TEMPLATE_V2), len(TEMPLATE_V2), COMMIT_B)
    kept = files[TEMPLATE_DATED]
    assert (kept.superseded_from, kept.superseded_on) == (TEMPLATE_REL, ON)
    assert (kept.sha256, kept.size) == (old.sha256, old.size)
    assert (kept.provenance, kept.revision) == (old.provenance, COMMIT_A)


def test_the_manifest_covers_both_copies(archive, fake_hub_factory):
    repull(archive, fake_hub_factory, TEMPLATE_V2)

    manifest = (model_dir(archive) / "manifest-sha256.txt").read_text(encoding="utf-8")
    assert f"{sha(TEMPLATE_V2)}  {TEMPLATE_REL}" in manifest.splitlines()
    assert f"{sha(TEMPLATE_V1)}  {TEMPLATE_DATED}" in manifest.splitlines()


def test_verify_reports_the_replaced_model_valid(archive, fake_hub_factory):
    from llm_preserver.verify import verify_archive

    repull(archive, fake_hub_factory, TEMPLATE_V2)

    [result] = verify_archive(archive).models
    assert result.state == "valid", result.problems
    assert result.unrecorded == []


def test_a_second_same_day_replacement_takes_the_next_slot(archive, fake_hub_factory):
    repull(archive, fake_hub_factory, TEMPLATE_V2)
    repull(archive, fake_hub_factory, TEMPLATE_V3, commit="c" * 40)

    root = model_dir(archive)
    assert (root / TEMPLATE_DATED).read_bytes() == TEMPLATE_V1
    assert (root / f"{TEMPLATE_DATED}.2").read_bytes() == TEMPLATE_V2
    assert (root / TEMPLATE_REL).read_bytes() == TEMPLATE_V3
    files = entries(archive)
    assert files[f"{TEMPLATE_DATED}.2"].sha256 == sha(TEMPLATE_V2)
    assert files[f"{TEMPLATE_DATED}.2"].superseded_from == TEMPLATE_REL
    assert files[TEMPLATE_DATED].sha256 == sha(TEMPLATE_V1)


def test_a_missing_target_is_downloaded_with_no_superseded_entry(archive, fake_hub_factory):
    from llm_preserver.file_locks import unlink_locked

    unlink_locked(model_dir(archive) / TEMPLATE_REL)

    repull(archive, fake_hub_factory, TEMPLATE_V2)

    assert (model_dir(archive) / TEMPLATE_REL).read_bytes() == TEMPLATE_V2
    assert not any(entry.is_superseded for entry in entries(archive).values())
    assert not (model_dir(archive) / TEMPLATE_DATED).exists()


def test_a_file_appearing_at_the_dated_name_before_the_move_is_never_overwritten(
    archive, fake_hub_factory
):
    # The download runs after planning chose the name and before the
    # move, so a download that plants a file there is the race window.
    intruder = model_dir(archive) / TEMPLATE_DATED
    client = fake_hub_factory(files=hub_files({TEMPLATE: TEMPLATE_V2}), commit=COMMIT_B)
    real_download = client.download

    def download_then_intrude(*args, **kwargs):
        path = real_download(*args, **kwargs)
        intruder.write_bytes(b"not the tool's")
        return path

    client.download = download_then_intrude

    with pytest.raises(hub.PullIntegrityError):
        do_pull(archive, client, replace=[TEMPLATE])

    assert intruder.read_bytes() == b"not the tool's"
    assert (model_dir(archive) / TEMPLATE_REL).read_bytes() == TEMPLATE_V1
    assert entries(archive)[TEMPLATE_REL].sha256 == sha(TEMPLATE_V1)
