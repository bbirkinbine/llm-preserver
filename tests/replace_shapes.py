"""Shared shapes for the spec 0027 ``--replace`` tests (passes 3 and 4).

Plain module, no fixtures, like ``staging_shapes.py``. One hf-snapshot
repo modelled on the live trigger (``tencent/Hy4-flash``): a weight, a
hashed (LFS) tokenizer, a hash-less chat template and generation config,
and a README. ``hub_files`` builds the repo with any file's content
overridden, so a test changes exactly the file it is about.

``llm_preserver`` is imported lazily inside function bodies, so a
contract that does not exist yet fails the test that needs it rather
than the collection of every test that imports this module.
"""

import datetime
import hashlib
from pathlib import Path
from typing import Any

REPO_ID = "tencent/Hy4-flash"
COMMIT_A = "a" * 40  # FakeHubClient's default commit: the first pull
COMMIT_B = "b" * 40  # the re-pull that finds upstream changes
ON = datetime.date(2026, 11, 20)

WEIGHT = "model.safetensors"
TOKENIZER = "tokenizer.json"  # LFS: the hub publishes its sha256
TEMPLATE = "chat_template.jinja"  # plain git file: no hub hash
GEN_CONFIG = "generation_config.json"
README = "README.md"

TEMPLATE_REL = f"hf-snapshot/{TEMPLATE}"
TOKENIZER_REL = f"hf-snapshot/{TOKENIZER}"
GEN_CONFIG_REL = f"hf-snapshot/{GEN_CONFIG}"
WEIGHT_REL = f"hf-snapshot/{WEIGHT}"
README_REL = "hf-snapshot/docs/tencent--Hy4-flash/README.md"

TEMPLATE_DATED = f"{TEMPLATE_REL}.superseded-2026-11-20"
README_DATED = f"{README_REL}.superseded-2026-11-20"
TOKENIZER_DATED = f"{TOKENIZER_REL}.superseded-2026-11-20"

V1: dict[str, tuple[bytes, bool]] = {
    WEIGHT: (b"weight bytes v1", True),
    TOKENIZER: (b'{"tokenizer": "v1"}', True),
    TEMPLATE: (b"{{ the template that shipped with the weights }}", False),
    GEN_CONFIG: (b'{"temperature": 0.7}', False),
    README: (b"# Hy4-flash\n", False),
}

# Changed content. Hash-less files change size (the only change a
# hash-less file can show); the tokenizer keeps its size and changes its
# bytes, so its conflict is the hash kind.
TEMPLATE_V2 = b"{{ the template upstream fixed after release }}!!"
TEMPLATE_V3 = b"{{ fixed again, the same day, by upstream }}!!!!!!!"
TOKENIZER_V2 = b'{"tokenizer": "v2"}'
GEN_CONFIG_V2 = b'{"temperature": 0.65}'
README_V2 = b"# Hy4-flash, revised card\n"
WEIGHT_V2 = b"weight bytes v2, retrained"

ALL = ["*"]


def hub_files(
    changed: dict[str, bytes] | None = None, extra: list[tuple[str, bytes, bool]] | None = None
) -> list[tuple[str, bytes, bool]]:
    """The repo's file list, ``changed`` hub paths given new content.

    ``extra`` appends files the v1 repo did not have, in order.
    """
    overrides = changed or {}
    files = [(path, overrides.get(path, data), lfs) for path, (data, lfs) in V1.items()]
    return files + list(extra or [])


def sha(content: bytes) -> str:
    """SHA256 hex digest of ``content``."""
    return hashlib.sha256(content).hexdigest()


def model_dir(archive_root: Path) -> Path:
    """The repo's model directory (ADR 0003: one directory per repo)."""
    return archive_root / "models" / "tencent" / "Hy4-flash"


def pin_today(monkeypatch: Any, on: datetime.date = ON) -> None:
    """Fix the replacement date the planner stamps (UTC, via the module)."""
    import llm_preserver.supersede as supersede

    monkeypatch.setattr(supersede, "utc_today", lambda: on)


def do_pull(archive_root: Path, client: Any, **kwargs: Any) -> Path:
    """One non-interactive pull of the whole selection."""
    import llm_preserver.pull as pull

    kwargs.setdefault("include", ALL)
    kwargs.setdefault("confirm", lambda prompt: True)
    return pull.pull_model(archive_root, REPO_ID, client, **kwargs)


def archived(tmp_path: Path, fake_hub_factory: Any) -> Path:
    """An archive holding the v1 repo, pulled at ``COMMIT_A``."""
    from llm_preserver.archive import init_archive

    root = tmp_path / "archive"
    init_archive(root)
    do_pull(root, fake_hub_factory(files=hub_files(), commit=COMMIT_A))
    return root


def entries(archive_root: Path) -> dict[str, Any]:
    """Every recorded file entry in the model's record, by path."""
    from llm_preserver.records import load_record

    record = load_record(model_dir(archive_root))
    return {entry.path: entry for artifact in record.artifacts for entry in artifact.files}


def force_write(path: Path, content: bytes) -> None:
    """Overwrite a locked payload file (test setup only: simulated damage)."""
    from llm_preserver.file_locks import unlink_locked

    if path.exists():
        unlink_locked(path)
    path.write_bytes(content)


def plan_for(archive_root: Path, client: Any, **kwargs: Any) -> Any:
    """Run ``plan_downloads`` alone over the client's files and the record."""
    from llm_preserver.pull_plan import plan_downloads
    from llm_preserver.records import load_record

    info = client.repo_info(REPO_ID)
    return plan_downloads(
        info.files,
        "hf-snapshot",
        model_dir(archive_root),
        load_record(model_dir(archive_root)),
        repo_id=REPO_ID,
        commit=info.commit,
        **kwargs,
    )
