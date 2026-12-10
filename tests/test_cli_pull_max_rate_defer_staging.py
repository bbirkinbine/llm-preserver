"""Spec 0029 criterion 5: a capped pull that deferred files does not clear its staging leaf.

The review round's headline regression (2026-11-30, reproduced by both
reviewers): a deferred shard already fully staged by an earlier,
interrupted uncapped pull was deleted by the capped pull's success
cleanup, so the uncapped follow-up had to fetch it all again. Spec 0028
refused that capped pull, so the bytes were safe there. Now the leaf
stays whole (the deferred bytes and everything else in it) whenever the
pull deferred anything; the follow-up reuses the bytes and clears the
leaf when it succeeds. The control is the 0019 behavior: a capped pull
that deferred nothing still clears its leaf.

The staged shard is a sparse file of exactly its declared size, so no
50 GB of real bytes are written.
"""

import shutil

import click
import pytest
from http_limit_sized_hub import BIG, OVER, ROOMY_DISK, SELECT, SMALL, fresh, run_capped
from max_rate_cli_shapes import clear_env

BOOKKEEPING = ".cache/huggingface/download/tiny-chat-Q8_0.gguf.metadata"


@pytest.fixture(autouse=True)
def _no_inherited_cap_and_room_on_disk(monkeypatch):
    clear_env(monkeypatch)
    monkeypatch.setattr(shutil, "disk_usage", lambda path: ROOMY_DISK)


def leaf_of(archive):
    return archive / ".staging" / "bartowski" / "tiny-chat-GGUF"


def plant_bookkeeping(leaf):
    planted = leaf / BOOKKEEPING
    planted.parent.mkdir(parents=True, exist_ok=True)
    planted.write_text("etag bookkeeping\n", encoding="utf-8")
    return planted


def stage_big_fully(leaf):
    """BIG as an interrupted uncapped pull leaves it: complete, at its declared size."""
    staged = leaf / BIG
    staged.parent.mkdir(parents=True, exist_ok=True)
    with staged.open("wb") as handle:
        handle.truncate(OVER)
    return staged


def test_a_fully_staged_deferred_shard_survives_a_successful_capped_pull(tmp_path, monkeypatch):
    archive = fresh(tmp_path, "staged")
    staged = stage_big_fully(leaf_of(archive))

    client, result = run_capped(archive, monkeypatch, {BIG: OVER}, *SELECT, download_error=None)

    assert result.exit_code == 0, click.unstyle(result.output)
    assert client.download_calls == [SMALL, "README.md"]  # BIG was deferred, not fetched
    assert staged.is_file(), "the deferred shard's staged bytes were cleared"
    assert staged.stat().st_size == OVER


def test_the_rest_of_the_staging_leaf_survives_too(tmp_path, monkeypatch):
    archive = fresh(tmp_path, "leaf")
    leaf = leaf_of(archive)
    stage_big_fully(leaf)
    planted = plant_bookkeeping(leaf)

    _client, result = run_capped(archive, monkeypatch, {BIG: OVER}, *SELECT, download_error=None)

    assert result.exit_code == 0, click.unstyle(result.output)
    assert planted.is_file(), "a capped pull that deferred files cleared its staging leaf"
    # The capped download's own bookkeeping stays as well: the leaf is not emptied at all.
    assert (leaf / ".cache" / "huggingface" / "download" / f"{SMALL}.metadata").is_file()


def test_a_deferring_pull_with_no_deferred_bytes_staged_clears_its_leaf(tmp_path, monkeypatch):
    """Nothing deferred is staged: the leaf holds only bookkeeping, so it is cleared.

    Review round 2 (Brian, 2026-11-30): a kept bookkeeping-only leaf made
    `verify` report an abandoned download for a healthy pull.
    """
    archive = fresh(tmp_path, "clean")

    _client, result = run_capped(archive, monkeypatch, {BIG: OVER}, *SELECT, download_error=None)

    assert result.exit_code == 0, click.unstyle(result.output)
    leaf = leaf_of(archive)
    assert not (leaf / ".cache" / "huggingface" / "download" / f"{SMALL}.metadata").exists()


def test_a_deferred_shard_staged_short_of_its_size_does_not_keep_the_leaf(tmp_path, monkeypatch):
    """Only a complete staged copy (exact hub size) is worth keeping; a short one is not."""
    archive = fresh(tmp_path, "short")
    leaf = leaf_of(archive)
    leaf.mkdir(parents=True, exist_ok=True)
    (leaf / BIG).write_bytes(b"partial")

    _client, result = run_capped(archive, monkeypatch, {BIG: OVER}, *SELECT, download_error=None)

    assert result.exit_code == 0, click.unstyle(result.output)
    assert not (leaf / BIG).exists()


def test_control_a_capped_pull_that_deferred_nothing_still_clears_its_leaf(tmp_path, monkeypatch):
    archive = fresh(tmp_path, "nothing-deferred")
    leaf = leaf_of(archive)
    planted = plant_bookkeeping(leaf)

    client, result = run_capped(archive, monkeypatch, {}, *SELECT, download_error=None)

    assert result.exit_code == 0, click.unstyle(result.output)
    assert client.download_calls == [SMALL, BIG, "README.md"]  # honest sizes: nothing deferred
    assert not planted.exists()
    assert not (leaf / ".cache" / "huggingface" / "download" / f"{SMALL}.metadata").exists()
