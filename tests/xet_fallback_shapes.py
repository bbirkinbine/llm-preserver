"""Shared shapes for the spec 0030 pass 4 tests (transfer + retry).

Plain helpers, no fixtures, like ``progress_wiring_shapes.py``, which
this module builds on (same repo, same three files, same ``do_pull``).
The hub double is the shared ``FakeHubClient``: ``served_bytes``
corrupts the first fetch, ``plain_http_served_bytes`` the retry,
``forced_http`` plays a capped / ``HF_HUB_DISABLE_XET`` client, and
``plain_http_too_large`` makes the retry meet the plain-HTTP limit.

The installed client versions are pinned by patching
``installed_clients`` where the transfer phase binds it, so the record
and the log line carry known values whatever is installed. Every
archive lives in ``tmp_path``; never a real one.
"""

import hashlib
from pathlib import Path
from typing import Any

import pytest
from fake_hub import FakeHubClient
from progress_wiring_shapes import (
    COMMIT,
    HUB_FILES,
    Q4_BYTES,
    Q4_NAME,
    Q8_BYTES,
    Q8_NAME,
    README_BYTES,
    README_NAME,
    REPO_ID,
    RecordingProgress,
    archive_tree,
    do_pull,
    model_dir,
    staging_leaf,
)

import llm_preserver.hub as hub
from llm_preserver.hub.client_versions import InstalledClients
from llm_preserver.records import FileEntry, load_record

__all__ = [
    "COMMIT",
    "CORRUPT",
    "HUB_FILES",
    "HUB_VERSION",
    "Q4_BYTES",
    "Q4_NAME",
    "Q8_BYTES",
    "Q8_NAME",
    "README_BYTES",
    "README_NAME",
    "REPO_ID",
    "RETRY_CORRUPT",
    "XET_VERSION",
    "RecordingProgress",
    "archive_tree",
    "bookkeeping",
    "corrupt_q4_client",
    "do_pull",
    "entries_by_name",
    "fake_client",
    "integrity_stop",
    "messages",
    "model_dir",
    "pin_client_versions",
    "sha",
    "staging_leaf",
]

HUB_VERSION = "1.33.0"
XET_VERSION = "1.8.2"
# Same length as Q4_BYTES / Q8_BYTES (15 B), so only the hash differs:
# the declared size still matches and the SHA-256 gate is what fires.
CORRUPT = b"corrupted bytes"
RETRY_CORRUPT = b"still corrupted"
assert len(CORRUPT) == len(RETRY_CORRUPT) == len(Q4_BYTES) == len(Q8_BYTES)


def sha(data: bytes) -> str:
    """SHA-256 hex digest of ``data``."""
    return hashlib.sha256(data).hexdigest()


def pin_client_versions(monkeypatch: Any, hf_xet: str | None = XET_VERSION) -> None:
    """Make the transfer phase see fixed client versions.

    Patched where ``pull_transfer`` (and, should the implementation bind
    it there, ``pull_fetch``) imports the name, and at its home module.
    ``raising=False``: until the name is imported into the transfer
    phase, each test fails on its own missing behaviour rather than on
    this patch.
    """
    import llm_preserver.hub.client_versions as client_versions
    import llm_preserver.pull_fetch as pull_fetch
    import llm_preserver.pull_transfer as pull_transfer

    pinned = InstalledClients(HUB_VERSION, hf_xet)
    for module in (pull_transfer, pull_fetch, client_versions):
        monkeypatch.setattr(module, "installed_clients", lambda: pinned, raising=False)


def entries_by_name(root: Path) -> dict[str, FileEntry]:
    """The live record entries of the pulled repo, keyed by file basename."""
    record = load_record(model_dir(root))
    return {
        Path(entry.path).name: entry
        for artifact in record.artifacts
        for entry in artifact.files
        if not entry.is_superseded
    }


def bookkeeping(root: Path, name: str) -> Path:
    """The client's ``.metadata`` sidecar for ``name`` in the staging leaf."""
    return staging_leaf(root) / ".cache" / "huggingface" / "download" / f"{name}.metadata"


def messages(caplog: Any, level: int) -> list[str]:
    """Rendered messages of ``llm_preserver`` records at exactly ``level``."""
    return [
        record.getMessage()
        for record in caplog.records
        if record.levelno == level and record.name.startswith("llm_preserver")
    ]


def fake_client(**overrides: Any) -> FakeHubClient:
    """The shared hub double over ``HUB_FILES`` (Q4, Q8, README)."""
    overrides.setdefault("files", HUB_FILES)
    return FakeHubClient(**overrides)


def corrupt_q4_client(**overrides: Any) -> FakeHubClient:
    """A hub double whose first Q4 fetch serves ``CORRUPT`` (hash mismatch)."""
    return fake_client(served_bytes={Q4_NAME: CORRUPT}, **overrides)


def integrity_stop(root: Path, client: Any) -> hub.PullIntegrityError:
    """Pull and return the ``PullIntegrityError`` the pull must stop with."""
    with pytest.raises(hub.PullIntegrityError) as excinfo:
        do_pull(root, client)
    return excinfo.value
