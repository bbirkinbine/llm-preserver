"""Tests for llm_preserver.pull — doc placement and --refresh-docs.

Spec 0003 review adjudications (2026-07-10): docs land under
``<format>/docs/<namespace>--<repo>/`` so source repos never collide,
and ``--refresh-docs`` is the explicit choice for replacing changed
upstream docs. Weights never honor the flag. Everything drives the
FakeHubClient from conftest; no network.
"""

import hashlib

import pytest

import llm_preserver.hub as hub
import llm_preserver.pull as pull
from llm_preserver.archive import init_archive
from llm_preserver.records import load_record

REPO_ID = "bartowski/tiny-chat-GGUF"
OTHER_REPO_ID = "unsloth/tiny-chat-GGUF"
Q4_NAME = "tiny-chat-Q4_K_M.gguf"
Q4_BYTES = b"q4 weight bytes"
README_BYTES = b"# tiny-chat quantized\n"
HUB_FILES = [
    (Q4_NAME, Q4_BYTES, True),
    ("README.md", README_BYTES, False),
]
DOCS_REL = "gguf/docs/bartowski--tiny-chat-GGUF"
OTHER_DOCS_REL = "gguf/docs/unsloth--tiny-chat-GGUF"


@pytest.fixture
def archive(tmp_path):
    root = tmp_path / "archive"
    init_archive(root)
    return root


def make_client(fake_hub_factory, **overrides):
    overrides.setdefault("files", HUB_FILES)
    return fake_hub_factory(**overrides)


def do_pull(archive_root, client, repo_id=REPO_ID, **kwargs):
    kwargs.setdefault("include", ["*Q4_K_M*"])
    kwargs.setdefault("confirm", lambda prompt: True)
    return pull.pull_model(archive_root, repo_id, client, **kwargs)


def model_dir(archive_root):
    return archive_root / "models" / "bartowski" / "tiny-chat-GGUF"


def test_changed_doc_without_flag_hard_stops_naming_refresh_docs(archive, fake_hub_factory):
    do_pull(archive, make_client(fake_hub_factory))
    changed = make_client(
        fake_hub_factory,
        files=[(Q4_NAME, Q4_BYTES, True), ("README.md", b"# tiny-chat quantized, v2\n", False)],
    )

    with pytest.raises(hub.PullIntegrityError) as excinfo:
        do_pull(archive, changed)

    assert "--refresh-docs" in str(excinfo.value)
    # The archived doc is untouched.
    assert (model_dir(archive) / DOCS_REL / "README.md").read_bytes() == README_BYTES


def test_the_doc_stop_raises_the_typed_carrier(archive, fake_hub_factory):
    # Spec 0020: the CLI owes this stop a recovery command, and it
    # dispatches on the exception TYPE — never by matching
    # "--refresh-docs" in the message, which is the substring-satisfied
    # guard spec 0017 had to fix. The carrier subclasses
    # PullIntegrityError, so the fault domain (exit 5) does not move.
    do_pull(archive, make_client(fake_hub_factory))
    changed = make_client(
        fake_hub_factory,
        files=[(Q4_NAME, Q4_BYTES, True), ("README.md", b"# tiny-chat quantized, v2\n", False)],
    )

    with pytest.raises(hub.PullDocRefreshError) as excinfo:
        do_pull(archive, changed)

    assert isinstance(excinfo.value, hub.PullIntegrityError)


def test_the_doc_stop_names_the_model_directory(archive, fake_hub_factory):
    # Absorbed into spec 0020 from the 0014 review round: a planning
    # error names a
    # path relative to the model directory without naming the directory,
    # so the human cannot go look at the file it is talking about.
    do_pull(archive, make_client(fake_hub_factory))
    changed = make_client(
        fake_hub_factory,
        files=[(Q4_NAME, Q4_BYTES, True), ("README.md", b"# tiny-chat quantized, v2\n", False)],
    )

    with pytest.raises(hub.PullIntegrityError) as excinfo:
        do_pull(archive, changed)

    assert str(model_dir(archive)) in str(excinfo.value)


def test_refresh_docs_replaces_changed_doc_and_relocks(archive, fake_hub_factory, monkeypatch):
    import datetime

    import llm_preserver.supersede as supersede

    monkeypatch.setattr(supersede, "utc_today", lambda: datetime.date(2026, 11, 20))
    do_pull(archive, make_client(fake_hub_factory))
    new_readme = b"# tiny-chat quantized, v2\n"
    changed = make_client(
        fake_hub_factory, files=[(Q4_NAME, Q4_BYTES, True), ("README.md", new_readme, False)]
    )

    do_pull(archive, changed, refresh_docs=True)

    doc = model_dir(archive) / DOCS_REL / "README.md"
    assert doc.read_bytes() == new_readme
    assert doc.stat().st_mode & 0o222 == 0  # re-locked after replacement
    files = {f.path: f for a in load_record(model_dir(archive)).artifacts for f in a.files}
    entry = files[f"{DOCS_REL}/README.md"]
    assert entry.sha256 == hashlib.sha256(new_readme).hexdigest()
    assert entry.size == len(new_readme)
    manifest = (model_dir(archive) / "manifest-sha256.txt").read_text(encoding="utf-8")
    assert hashlib.sha256(new_readme).hexdigest() in manifest
    # Spec 0027 criterion 9: the archived card is kept, not discarded —
    # it moves aside under a dated name, stays locked, and stays recorded.
    kept_rel = f"{DOCS_REL}/README.md.superseded-2026-11-20"
    kept = model_dir(archive) / kept_rel
    assert kept.read_bytes() == README_BYTES
    assert kept.stat().st_mode & 0o222 == 0
    assert files[kept_rel].sha256 == hashlib.sha256(README_BYTES).hexdigest()
    assert files[kept_rel].superseded_from == f"{DOCS_REL}/README.md"
    assert f"{hashlib.sha256(README_BYTES).hexdigest()}  {kept_rel}" in manifest


def test_refresh_docs_never_replaces_changed_weights(archive, fake_hub_factory):
    do_pull(archive, make_client(fake_hub_factory))
    changed = make_client(
        fake_hub_factory,
        files=[(Q4_NAME, b"q4 weight bytes v2", True), ("README.md", README_BYTES, False)],
    )

    with pytest.raises(hub.PullIntegrityError) as excinfo:
        do_pull(archive, changed, refresh_docs=True)

    assert "--refresh-docs" not in str(excinfo.value)
    # Exact type, never isinstance: the doc carrier is a subclass, so an
    # isinstance check would still pass if the weight branch started
    # raising it — and the CLI would then offer --refresh-docs as the
    # way out of a payload conflict (spec 0020).
    assert type(excinfo.value) is hub.PullIntegrityError
    assert (model_dir(archive) / "gguf" / Q4_NAME).read_bytes() == Q4_BYTES


def test_the_weight_stop_names_the_model_directory(archive, fake_hub_factory):
    # Same criterion as the doc stop (spec 0020): the conflicting file's
    # path is model-dir relative and means nothing on its own.
    do_pull(archive, make_client(fake_hub_factory))
    changed = make_client(
        fake_hub_factory,
        files=[(Q4_NAME, b"q4 weight bytes v2", True), ("README.md", README_BYTES, False)],
    )

    with pytest.raises(hub.PullIntegrityError) as excinfo:
        do_pull(archive, changed)

    assert str(model_dir(archive)) in str(excinfo.value)
