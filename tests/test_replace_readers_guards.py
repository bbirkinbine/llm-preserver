"""Spec 0027 pass 5: readers that already treat superseded copies right.

Criterion 12. A superseded copy stays in ``artifact.files`` as an
ordinary ``FileEntry``, so ``verify``, the manifest, ``remove`` and the
picker cover it with no code change, and ``views`` skips it because its
name does not end in ``.gguf``. These pass on arrival; they exist so a
future reader that special-cases superseded entries (or one that starts
matching ``*.gguf*``) fails a test instead of shipping. ``tmp_path``
archives only; the replacement runs through the real pull path.
"""

import hashlib

import click
import pytest
from replace_shapes import (
    COMMIT_B,
    REPO_ID,
    TEMPLATE,
    TEMPLATE_DATED,
    TEMPLATE_REL,
    TEMPLATE_V2,
    V1,
    archived,
    do_pull,
    entries,
    force_write,
    hub_files,
    model_dir,
    pin_today,
    sha,
)
from typer.testing import CliRunner

from llm_preserver.archive import init_archive
from llm_preserver.archive_status import picker_status
from llm_preserver.cli import app
from llm_preserver.file_locks import unlink_locked
from llm_preserver.records import MANIFEST_FILENAME
from llm_preserver.verify import verify_archive
from llm_preserver.views import scan_view_sources

runner = CliRunner()

TEMPLATE_V1 = V1[TEMPLATE][0]


@pytest.fixture
def replaced(tmp_path, fake_hub_factory, monkeypatch):
    """An archive whose template was replaced at COMMIT_B, the old copy kept."""
    pin_today(monkeypatch)
    root = archived(tmp_path, fake_hub_factory)
    client = fake_hub_factory(files=hub_files({TEMPLATE: TEMPLATE_V2}), commit=COMMIT_B)
    do_pull(root, client, replace=[TEMPLATE])
    return root


def one_result(archive_root):
    [result] = verify_archive(archive_root).models
    return result


# --- verify audits the superseded copy as a recorded file --------------


def test_verify_reports_the_model_valid_with_nothing_unrecorded(replaced):
    result = one_result(replaced)

    assert result.state == "valid", result.problems
    assert result.unrecorded == []


def test_deleting_the_superseded_copy_makes_the_model_incomplete(replaced):
    unlink_locked(model_dir(replaced) / TEMPLATE_DATED)

    result = one_result(replaced)

    assert result.state == "incomplete"
    assert [problem.path for problem in result.problems] == [TEMPLATE_DATED]


def test_damaging_the_superseded_copy_makes_the_model_invalid(replaced):
    # Same size, different bytes: only a hash check against the copy's
    # own recorded sha256 can see it.
    target = model_dir(replaced) / TEMPLATE_DATED
    force_write(target, bytes(len(TEMPLATE_V1)))

    result = one_result(replaced)

    assert result.state == "invalid"
    assert [problem.path for problem in result.problems] == [TEMPLATE_DATED]


# --- the manifest covers it --------------------------------------------


def test_every_manifest_line_matches_the_bytes_on_disk(replaced):
    root = model_dir(replaced)
    lines = (root / MANIFEST_FILENAME).read_text(encoding="utf-8").splitlines()
    pairs = [line.split("  ", 1) for line in lines]

    assert [path for _, path in pairs if path == TEMPLATE_DATED] == [TEMPLATE_DATED]
    for digest, path in pairs:
        assert hashlib.sha256((root / path).read_bytes()).hexdigest() == digest, path


# --- views never makes a superseded copy eligible ----------------------

LIVE_GGUF = "gguf/tiny-chat-Q4_K_M.gguf"
KEPT_GGUF = f"{LIVE_GGUF}.superseded-2026-11-20"


def test_views_never_picks_a_superseded_gguf(tmp_path, write_model, sample_record_dict):
    # A weight is never replaced, so no pull makes this shape; a
    # hand-built record pins that the scan would still skip it.
    root = tmp_path / "archive"
    init_archive(root)
    live, kept = b"live gguf", b"kept gguf"
    record = sample_record_dict(record_schema_version=5)
    record["artifacts"][0]["files"] = [
        {"path": LIVE_GGUF, "sha256": sha(live), "size": len(live), "source": "original"},
        {
            "path": KEPT_GGUF,
            "sha256": sha(kept),
            "size": len(kept),
            "source": "original",
            "superseded_from": LIVE_GGUF,
            "superseded_on": "2026-11-20",
        },
    ]
    directory = write_model(root, record)
    (directory / "gguf").mkdir()
    (directory / LIVE_GGUF).write_bytes(live)
    (directory / KEPT_GGUF).write_bytes(kept)

    [model] = scan_view_sources(root).models

    assert [file.sha256 for file in model.eligible] == [sha(live)]
    assert KEPT_GGUF in [skip.path for skip in model.skips]


# --- remove --include matches it by its archived path ------------------


def test_remove_by_archived_path_takes_only_the_superseded_copy(replaced):
    result = runner.invoke(
        app,
        [
            "remove",
            REPO_ID,
            str(replaced),
            "--include",
            f"{TEMPLATE_REL}.superseded-*",
            "--yes",
        ],
    )
    assert result.exit_code == 0, click.unstyle(result.output)

    root = model_dir(replaced)
    assert not (root / TEMPLATE_DATED).exists()
    assert (root / TEMPLATE_REL).read_bytes() == TEMPLATE_V2
    files = entries(replaced)
    assert TEMPLATE_DATED not in files
    assert files[TEMPLATE_REL].sha256 == sha(TEMPLATE_V2)


def test_verify_is_valid_after_removing_the_superseded_copy(replaced):
    runner.invoke(
        app,
        ["remove", REPO_ID, str(replaced), "--include", f"{TEMPLATE_REL}.superseded-*", "--yes"],
    )

    result = one_result(replaced)

    assert result.state == "valid", result.problems
    assert result.unrecorded == []


# --- the picker does not count it as the hub file ----------------------


def picker_for(archive_root, client):
    return picker_status(archive_root, REPO_ID, client.repo_info(REPO_ID)).files


def test_the_picker_shows_the_replaced_file_archived(replaced, fake_hub_factory):
    client = fake_hub_factory(files=hub_files({TEMPLATE: TEMPLATE_V2}), commit=COMMIT_B)

    assert picker_for(replaced, client)[TEMPLATE].state == "archived"


def test_the_kept_old_bytes_do_not_make_the_old_hub_file_read_archived(replaced, fake_hub_factory):
    # The superseded copy holds exactly the v1 bytes. Against a v1
    # listing, the file is still not archived at its hub path: only the
    # live copy (v2) sits there.
    client = fake_hub_factory(files=hub_files())

    status = picker_for(replaced, client)[TEMPLATE]

    assert status.state != "archived"
    assert status.state == "upstream-changed"
