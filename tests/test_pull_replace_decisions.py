"""Spec 0027 criteria 3, 12 and 13: three decisions from the review round.

- Criterion 3 widened the weight list again (more suffixes plus split
  shapes); a split weight under ``--replace '*'`` still stops.
- Criterion 12: a crash after the move, then upstream moves again. The
  file in place (the intermediate version) matches neither record nor
  hub; with the recorded copy left unrecorded at a dated name it is kept
  as a second dated copy and replaced. With no leftover it may be damage,
  and the pull still refuses, pointing at ``verify``.
- Criterion 13: a basename whose dated name would exceed 255 UTF-8 bytes
  gets a plain ``PullIntegrityError``, names ``remove --include``, and
  the CLI prints no recovery command.

The crash seam is ``pull.update_record`` (``test_pull_replace_recovery``).
FakeHubClient only; ``tmp_path`` archives only.
"""

import logging
import stat

import pytest
from replace_shapes import (
    COMMIT_A,
    COMMIT_B,
    ON,
    REPO_ID,
    TEMPLATE,
    TEMPLATE_DATED,
    TEMPLATE_REL,
    TEMPLATE_V2,
    TEMPLATE_V3,
    V1,
    archived,
    do_pull,
    entries,
    force_write,
    hub_files,
    model_dir,
    pin_today,
    plan_for,
    sha,
)
from test_cli_pull_replace import (
    install_fake_hub,
    invoke,
    lead_in_lines,
    output_text,
    pull_args,
    stderr_text,
)
from test_pull_replace_recovery import fail_once_recording, verify_one

import llm_preserver.hub as hub
from llm_preserver.archive import init_archive
from llm_preserver.cli.resume_hint import DOC_REFRESH_LEAD_IN
from llm_preserver.selection import is_weight_file
from llm_preserver.supersede import dated_name_fits

COMMIT_C = "c" * 40
TEMPLATE_V1 = V1[TEMPLATE][0]
TEMPLATE_DATED_2 = f"{TEMPLATE_DATED}.2"  # the same day's second slot


def tree_bytes(root):
    return {str(p.relative_to(root)): p.read_bytes() for p in root.rglob("*") if p.is_file()}


def archive_with(tmp_path, fake_hub_factory, extra):
    """An archive holding the v1 repo plus ``extra`` files, at ``COMMIT_A``."""
    root = tmp_path / "archive"
    init_archive(root)
    do_pull(root, fake_hub_factory(files=hub_files(extra=extra), commit=COMMIT_A))
    return root


# --- criterion 3: the widened weight list ---------------------------------

LATER_SUFFIXES = [
    ".llamafile", ".ggml", ".keras", ".pdparams", ".tflite", ".mlmodel", ".nemo", ".npz", ".engine",
]  # fmt: skip
SPLIT_SHAPES = [
    "model.Q8_0.gguf-split-a", "m.gguf.part1of2", "m.gguf.part3", "m.safetensors.part1",
]  # fmt: skip


@pytest.mark.parametrize("suffix", LATER_SUFFIXES)
@pytest.mark.parametrize("case", [str.lower, str.upper])
def test_review_round_suffixes_are_weights_in_any_case(suffix, case):
    assert is_weight_file(f"sub/model{case(suffix)}") is True


@pytest.mark.parametrize("name", SPLIT_SHAPES)
@pytest.mark.parametrize("case", [str.lower, str.upper])
def test_split_weight_shapes_are_weights_in_any_case(name, case):
    assert is_weight_file(f"quants/{case(name)}") is True


@pytest.mark.parametrize(
    "name", ["model.safetensors.index.json", "tokenizer.pkl", "model.gguf.json", "notes.part1"]
)
def test_files_beside_weights_are_not_weights(name):
    assert is_weight_file(name) is False


def test_a_changed_split_weight_under_replace_star_stops_untouched(
    tmp_path, fake_hub_factory, monkeypatch
):
    pin_today(monkeypatch)
    split = "m.gguf.part1of2"
    root = archive_with(tmp_path, fake_hub_factory, [(split, b"split shard v1", True)])
    target = model_dir(root) / "hf-snapshot" / split
    changed = fake_hub_factory(
        files=hub_files(extra=[(split, b"split shard v2", True)]), commit=COMMIT_B
    )

    with pytest.raises(hub.PullIntegrityError) as excinfo:
        do_pull(root, changed, replace=["*"])

    assert type(excinfo.value) is hub.PullIntegrityError
    assert "no flag replaces it" in str(excinfo.value)
    assert target.read_bytes() == b"split shard v1"
    assert changed.download_calls == []


# --- criterion 12: upstream moved again after a crash ----------------------


@pytest.fixture
def archive(tmp_path, fake_hub_factory, monkeypatch):
    pin_today(monkeypatch)
    return archived(tmp_path, fake_hub_factory)


def client_at(fake_hub_factory, template, commit):
    return fake_hub_factory(files=hub_files({TEMPLATE: template}), commit=commit)


def test_an_intermediate_version_after_a_crash_is_kept_as_a_second_dated_copy(
    archive, fake_hub_factory, monkeypatch, caplog
):
    state = fail_once_recording(monkeypatch)
    with pytest.raises((hub.PullError, OSError)):
        do_pull(archive, client_at(fake_hub_factory, TEMPLATE_V2, COMMIT_B), replace=[TEMPLATE])
    assert not state["armed"], "the injected fault never fired"
    monkeypatch.undo()
    pin_today(monkeypatch)
    caplog.set_level(logging.INFO, logger="llm_preserver")

    do_pull(archive, client_at(fake_hub_factory, TEMPLATE_V3, COMMIT_C), replace=[TEMPLATE])

    home = model_dir(archive)
    recorded = entries(archive)
    live, first, second = (
        recorded[TEMPLATE_REL],
        recorded[TEMPLATE_DATED],
        recorded[TEMPLATE_DATED_2],
    )
    assert (live.sha256, live.revision, live.is_superseded) == (sha(TEMPLATE_V3), COMMIT_C, False)
    assert (first.sha256, first.revision, first.superseded_on) == (sha(TEMPLATE_V1), COMMIT_A, ON)
    assert (second.sha256, second.size) == (sha(TEMPLATE_V2), len(TEMPLATE_V2))
    assert (second.provenance, second.revision) == ("hashed-locally", None)
    assert (second.superseded_from, second.superseded_on) == (TEMPLATE_REL, ON)
    on_disk = {
        rel: (home / rel).read_bytes() for rel in (TEMPLATE_REL, TEMPLATE_DATED, TEMPLATE_DATED_2)
    }
    assert on_disk == {
        TEMPLATE_REL: TEMPLATE_V3, TEMPLATE_DATED: TEMPLATE_V1, TEMPLATE_DATED_2: TEMPLATE_V2,
    }  # fmt: skip
    assert all(stat.S_IMODE((home / rel).stat().st_mode) & 0o222 == 0 for rel in on_disk)
    result = verify_one(archive)
    assert (result.state, result.unrecorded) == ("valid", [])
    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert any(TEMPLATE_REL in m and TEMPLATE_DATED_2 in m for m in warnings), warnings


def test_the_same_bytes_in_place_with_no_leftover_copy_still_refuse(archive, fake_hub_factory):
    # Differential: the crash state above minus the dated copy. Without
    # a leftover nothing explains the bytes, so they may be damage.
    force_write(model_dir(archive) / TEMPLATE_REL, TEMPLATE_V2)
    before = tree_bytes(archive)
    rerun = client_at(fake_hub_factory, TEMPLATE_V3, COMMIT_C)

    with pytest.raises(hub.PullIntegrityError) as excinfo:
        do_pull(archive, rerun, replace=[TEMPLATE])

    assert type(excinfo.value) is hub.PullIntegrityError
    assert "verify" in str(excinfo.value)
    assert tree_bytes(archive) == before
    assert rerun.download_calls == []
    assert TEMPLATE_DATED not in entries(archive)


# --- criterion 13: a name too long to keep a dated copy -------------------

SUFFIX_BYTES = len(".superseded-2026-11-20")  # 22


def named(total_bytes, *, stem="x"):
    """A ``.json`` basename of exactly ``total_bytes`` UTF-8 bytes."""
    return stem + "x" * (total_bytes - len(stem) - len(".json")) + ".json"


LONG = named(240)  # 240 + 22 > 255
LONGEST_FITTING = named(255 - SUFFIX_BYTES)  # 233 + 22 == 255
LONG_DOC = named(240, stem="README.")  # a doc stem: is_doc_file is True


@pytest.mark.parametrize(
    ("basename", "fits"),
    [
        ("a" * 233, True),
        ("a" * 234, False),
        ("é" * 116 + "a", True),  # 117 characters, 233 bytes
        ("é" * 117, False),  # 117 characters, 234 bytes: bytes count, not characters
    ],
)
def test_dated_name_fits_counts_utf8_bytes_at_the_boundary(basename, fits):
    assert dated_name_fits(f"hf-snapshot/sub/{basename}") is fits


def long_named_archive(tmp_path, fake_hub_factory, monkeypatch, basename):
    """Archive ``basename`` at v1; return the archive and a v2 client."""
    pin_today(monkeypatch)
    root = archive_with(tmp_path, fake_hub_factory, [(basename, b'{"v": 1}', False)])
    client = fake_hub_factory(
        files=hub_files(extra=[(basename, b'{"v": 2, "edited": true}', False)]), commit=COMMIT_B
    )
    return root, client


@pytest.mark.parametrize("basename", [LONG, LONG_DOC], ids=["config", "doc"])
def test_a_name_too_long_for_a_dated_copy_is_a_plain_stop_naming_remove(
    tmp_path, fake_hub_factory, monkeypatch, basename
):
    assert len(basename.encode()) == 240
    root, client = long_named_archive(tmp_path, fake_hub_factory, monkeypatch, basename)

    with pytest.raises(hub.PullIntegrityError) as excinfo:
        plan_for(root, client)

    # Exact type: either carrier would make the CLI print a command.
    assert type(excinfo.value) is hub.PullIntegrityError
    message = str(excinfo.value)
    assert "no flag can replace it" in message
    assert "remove --include" in message
    assert "--refresh-docs" not in message


def test_the_longest_name_that_fits_still_gets_the_replaceable_stop(
    tmp_path, fake_hub_factory, monkeypatch
):
    assert len(LONGEST_FITTING.encode()) == 233
    root, client = long_named_archive(tmp_path, fake_hub_factory, monkeypatch, LONGEST_FITTING)

    with pytest.raises(hub.PullReplaceableError) as excinfo:
        plan_for(root, client)

    assert excinfo.value.hub_path == LONGEST_FITTING


@pytest.mark.parametrize(("basename", "commands"), [(LONG, 0), (LONG_DOC, 0), (LONGEST_FITTING, 1)])
def test_the_cli_prints_a_recovery_command_only_when_the_dated_name_fits(
    tmp_path, fake_hub_factory, monkeypatch, basename, commands
):
    # Differential: the 233-byte name proves the line would print here.
    root, client = long_named_archive(tmp_path, fake_hub_factory, monkeypatch, basename)
    install_fake_hub(monkeypatch, client)

    result = invoke(*pull_args(root, "--yes"))

    err = stderr_text(result)
    assert result.exit_code == 5, output_text(result)
    printed = lead_in_lines(err) + lead_in_lines(err, DOC_REFRESH_LEAD_IN)
    assert len(printed) == commands, err
    if commands == 0:
        assert "remove --include" in err
        assert f"llm-preserver pull {REPO_ID}" not in output_text(result)
