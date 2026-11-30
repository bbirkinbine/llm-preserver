"""Spec 0029 criteria 1, 3 and 7 in the core: ``prepare_pull`` defers over-limit downloads.

With ``defer_over_http_limit=True``, every planned download whose
declared size is over the client's plain-HTTP limit moves from
``plan.to_download`` into ``PullPreparation.deferred`` right after
planning, so ``needed_bytes`` and the size confirmation see only what
this pull fetches. The every-weight question is the exception: it
counts the human's whole selection, deferred files included, because
the uncapped follow-up completes that selection (spec 0029 non-goals,
review round 2026-11-30); as always it is asked only when this run has
work (spec 0014). Already-archived and adoptable files are never
deferred; a file exactly at the limit, or with no declared size, is not
over it. ``prep.selected`` stays the human's selection.

The limit is patched down to 50 bytes so the hub double serves honest,
tiny bodies (``MAX_HTTP_DOWNLOAD_SIZE`` is read at call time). No
network, ``FakeHubClient`` from conftest, archives in ``tmp_path``.
"""

import dataclasses
import json
import logging

import pytest
from huggingface_hub import constants as hf_constants

from llm_preserver.archive import init_archive
from llm_preserver.pull import pull_model
from llm_preserver.pull_prepare import prepare_pull

REPO_ID = "acme/tiny-GGUF"
LIMIT = 50
SMALL = "tiny-Q4_K_M.gguf"
BIG = "tiny-Q8_0.gguf"
OTHER = "tiny-Q6_K.gguf"
README = "README.md"
SMALL_BYTES = b"s" * 10
BIG_BYTES = b"b" * (LIMIT + 50)
README_BYTES = b"# tiny\n"
FILES = [
    (SMALL, SMALL_BYTES, True),
    (BIG, BIG_BYTES, True),
    # Left unselected, so the every-weight question stays out of the way.
    (OTHER, b"o" * 10, True),
    (README, README_BYTES, False),
]
BOTH = ["*Q4_K_M*", "*Q8_0*"]


@pytest.fixture(autouse=True)
def _small_limit(monkeypatch):
    monkeypatch.setattr(hf_constants, "MAX_HTTP_DOWNLOAD_SIZE", LIMIT)


@pytest.fixture
def archive(tmp_path):
    root = tmp_path / "archive"
    init_archive(root)
    return root


class SizeOverride:
    """Wrap a hub double so ``repo_info`` declares the given sizes."""

    def __init__(self, client, declared):
        self._client = client
        self._declared = declared

    def __getattr__(self, name):
        return getattr(self._client, name)

    def repo_info(self, repo_id, revision=None):
        info = self._client.repo_info(repo_id, revision)
        files = [
            dataclasses.replace(f, size=self._declared[f.path]) if f.path in self._declared else f
            for f in info.files
        ]
        return dataclasses.replace(info, files=files)


def hub(fake_hub_factory, files=FILES):
    return fake_hub_factory(files=files, repo_id=REPO_ID, base_model=None)


def prepare(archive, client, include=BOTH, asked=None, **kwargs):
    def confirm(prompt):
        if asked is not None:
            asked.append(prompt)
        return True

    return prepare_pull(archive, REPO_ID, client, include=include, confirm=confirm, **kwargs)


def paths(planned):
    return [p.repo_file.path for p in planned]


def archive_first(archive, client, include):
    pull_model(archive, REPO_ID, client, include=include, confirm=lambda prompt: True)


def test_an_over_limit_download_is_deferred_and_left_out_of_to_download(archive, fake_hub_factory):
    prep = prepare(archive, hub(fake_hub_factory), defer_over_http_limit=True)

    assert paths(prep.deferred) == [BIG]
    assert paths(prep.plan.to_download) == [SMALL, README]
    assert [f.path for f in prep.selected] == [SMALL, BIG, README]


def test_needed_bytes_exclude_the_deferred_file(archive, fake_hub_factory):
    prep = prepare(archive, hub(fake_hub_factory), defer_over_http_limit=True)

    assert prep.needed_bytes == len(SMALL_BYTES) + len(README_BYTES)


def test_without_the_flag_the_preparation_is_unchanged(archive, fake_hub_factory):
    explicit = prepare(archive, hub(fake_hub_factory), defer_over_http_limit=False)
    default = prepare(archive, hub(fake_hub_factory))

    for prep in (explicit, default):
        assert prep.deferred == ()
        assert paths(prep.plan.to_download) == [SMALL, BIG, README]
        assert prep.needed_bytes == len(SMALL_BYTES) + len(BIG_BYTES) + len(README_BYTES)


def test_an_archived_over_limit_file_is_not_deferred(archive, fake_hub_factory):
    archive_first(archive, hub(fake_hub_factory), ["*Q8_0*"])  # uncapped: no deferral

    prep = prepare(archive, hub(fake_hub_factory), defer_over_http_limit=True)

    assert prep.deferred == ()
    assert paths(prep.plan.to_download) == [SMALL]


def test_an_adoptable_on_disk_file_is_adopted_not_deferred(archive, fake_hub_factory):
    client = hub(fake_hub_factory)
    probe = prepare(archive, client)
    big_target = next(p.target_rel for p in probe.plan.to_download if p.repo_file.path == BIG)
    on_disk = probe.model_dir / big_target
    on_disk.parent.mkdir(parents=True, exist_ok=True)
    on_disk.write_bytes(BIG_BYTES)  # unrecorded, hash matches the hub: reconcile-by-hash

    prep = prepare(archive, client, defer_over_http_limit=True)

    assert prep.deferred == ()
    assert big_target in [entry.path for entry in prep.plan.adopted]
    assert BIG not in paths(prep.plan.to_download)


def test_a_file_exactly_at_the_limit_is_not_deferred(archive, fake_hub_factory):
    client = SizeOverride(hub(fake_hub_factory), {BIG: LIMIT})

    prep = prepare(archive, client, defer_over_http_limit=True)

    assert prep.deferred == ()
    assert BIG in paths(prep.plan.to_download)


def test_one_byte_over_the_limit_is_deferred(archive, fake_hub_factory):
    client = SizeOverride(hub(fake_hub_factory), {BIG: LIMIT + 1})

    prep = prepare(archive, client, defer_over_http_limit=True)

    assert paths(prep.deferred) == [BIG]


def test_a_file_with_no_declared_size_is_not_deferred(archive, fake_hub_factory):
    client = SizeOverride(hub(fake_hub_factory), {BIG: None})

    prep = prepare(archive, client, defer_over_http_limit=True)

    assert prep.deferred == ()
    assert BIG in paths(prep.plan.to_download)


# --- pull_model: the flag, the seam, the record, the no-op line --------------


def pull(archive, client, include=BOTH, **kwargs):
    asked: list[str] = []

    def confirm(prompt):
        asked.append(prompt)
        return True

    model_dir = pull_model(archive, REPO_ID, client, include=include, confirm=confirm, **kwargs)
    return model_dir, asked


def recorded(model_dir):
    record = json.loads((model_dir / "model-record.json").read_text())
    return [entry["path"] for artifact in record["artifacts"] for entry in artifact["files"]]


def test_pull_model_with_the_flag_downloads_only_the_fetchable_files(archive, fake_hub_factory):
    client = hub(fake_hub_factory)

    model_dir, _asked = pull(archive, client, defer_over_http_limit=True)

    assert client.download_calls == [SMALL, README]
    assert not any(path.endswith(BIG) for path in recorded(model_dir))


def test_the_size_question_counts_only_what_this_pull_fetches(archive, fake_hub_factory):
    _model_dir, asked = pull(archive, hub(fake_hub_factory), defer_over_http_limit=True)

    needed = len(SMALL_BYTES) + len(README_BYTES)
    assert asked == [f"pull 2 of 2 files ({needed} B to download) from {REPO_ID}?"]


def test_on_planned_receives_the_preparation_with_its_deferred_files(archive, fake_hub_factory):
    seen = []

    pull(archive, hub(fake_hub_factory), defer_over_http_limit=True, on_planned=seen.append)

    assert len(seen) == 1
    assert paths(seen[0].deferred) == [BIG]
    assert paths(seen[0].plan.to_download) == [SMALL, README]


def test_a_deferred_only_re_pull_is_a_no_op_naming_the_deferred_count(
    archive, fake_hub_factory, caplog
):
    archive_first(archive, hub(fake_hub_factory), ["*Q4_K_M*"])
    client = hub(fake_hub_factory)
    no_op = []
    caplog.set_level(logging.INFO, logger="llm_preserver")

    model_dir, asked = pull(
        archive, client, defer_over_http_limit=True, on_no_op=lambda: no_op.append(True)
    )

    assert client.download_calls == []
    assert asked == []
    assert no_op == [True]
    messages = [r.getMessage() for r in caplog.records]
    assert (
        "nothing to pull under the cap: every other selected file is already archived in "
        f"{model_dir}; 1 deferred"
    ) in messages, messages
    assert not any(m.startswith("nothing to pull: every selected file") for m in messages)
