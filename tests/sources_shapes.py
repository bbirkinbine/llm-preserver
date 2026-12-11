"""Archive-side helpers for the engine-source tests (spec 0031).

Companion to ``git_shapes`` (which builds the upstreams): markers, the
archive under test, the test ``file://`` ``UrlPolicy``, and thin calls
into the planned ``llm_preserver.sources`` API. Every product import is
lazy, inside the helper, so collection never depends on the planned
modules existing (the ``*_shapes.py`` convention).
"""

import copy
import json
import shutil
import subprocess
import tempfile
from pathlib import Path

from git_shapes import GIT, Upstream, git, git_env

# (url, substrings of its userinfo that no refusal may echo): criterion 1.
USERINFO_LEAKS = [
    ("https://alice:s3cret@github.com/acme/engine", ["s3cret", "alice"]),
    ("https://s3cret@github.com/acme/engine", ["s3cret"]),
    # An '@' in the password: the userinfo runs to the *last* '@'.
    ("https://u:p@ss@github.com/o/r", ["p@ss", "ss@github"]),
    ("https://me@example.com:ghp_SECRET1@github.com/o/r", ["SECRET1", "me@example"]),
    # A '/', a space, or a quote inside the password.
    ("https://user:pa/SECRET2@github.com/o/r", ["SECRET2", "pa/"]),
    ("https://user:p SECRET3@github.com/o/r", ["SECRET3"]),
    ('https://user:p"SECRET4@github.com/o/r', ["SECRET4"]),
    ("https://user:p'SECRET5@github.com/o/r", ["SECRET5"]),
    ("https://user:p<SECRET6@github.com/o/r", ["SECRET6"]),
]


def write_marker(root: Path, content: dict[str, object]) -> None:
    """Overwrite ``root``'s ``archive.json`` with ``content`` verbatim."""
    (root / "archive.json").write_text(json.dumps(content), encoding="utf-8")


def read_marker(root: Path) -> dict[str, object]:
    """``root``'s ``archive.json`` as a dict."""
    loaded: dict[str, object] = json.loads((root / "archive.json").read_text(encoding="utf-8"))
    return loaded


def new_archive(base: Path, marker: dict[str, object] | None = None) -> Path:
    """An initialized archive at ``base/archive``, optionally re-marked.

    Initialized through the product's own ``init_archive`` (imported
    lazily, per the module docstring), then given ``marker`` verbatim
    when one is passed — the marker-gate tests need exact versions.
    """
    from llm_preserver.archive import init_archive

    root = base / "archive"
    init_archive(root)
    if marker is not None:
        write_marker(root, marker)
    return root


def file_policy() -> object:
    """The test ``UrlPolicy``: HTTPS plus ``file://`` upstreams (plan seam)."""
    from llm_preserver.sources.urls import UrlPolicy

    return UrlPolicy(allow_file=True)


def add_upstream(root: Path, url: str, **kwargs: object) -> object:
    """``add_source`` under the test ``file://`` policy."""
    from llm_preserver.sources.add import add_source

    return add_source(root, url, policy=file_policy(), **kwargs)


def sync(root: Path, **kwargs: object) -> object:
    """``sync_sources`` under the test ``file://`` policy."""
    from llm_preserver.sources.sync import sync_sources

    return sync_sources(root, policy=file_policy(), **kwargs)


def sources_json(root: Path) -> dict[str, object]:
    """``sources/sources.json`` as a dict."""
    loaded: dict[str, object] = json.loads(
        (root / "sources" / "sources.json").read_text(encoding="utf-8")
    )
    return loaded


def is_iso_utc(value: object) -> bool:
    """True for an ISO-8601 timestamp (string or datetime) at UTC offset zero."""
    from datetime import datetime, timedelta

    stamp = value if isinstance(value, datetime) else datetime.fromisoformat(str(value))
    return stamp.utcoffset() == timedelta(0)


def source_dir(root: Path, upstream: Upstream) -> Path:
    """Where the archive keeps ``upstream``'s bare repo (spec criterion 1)."""
    return root / "sources" / upstream.host.lower() / upstream.owner / f"{upstream.repo}.git"


def pin_ref(sha: str) -> str:
    """Where the tool keeps a pin (Checkpoint 1 amendment 1)."""
    return f"refs/llm-preserver/pinned/{sha.lower()}"


def pin(root: Path, url: str, sha: str, **kwargs: object) -> object:
    """``pin_source`` under the test ``file://`` policy (spec 0031 pass 2)."""
    from llm_preserver.sources.pin import pin_source

    return pin_source(root, url, sha, policy=file_policy(), **kwargs)


def record_pin(root: Path, upstream: Upstream, sha: str) -> None:
    """A pin as a finished ``sources pin`` leaves it, with no submodules.

    Writes the ref and the ``sources.json`` pin entry in the file format
    pass 1 already fixed (``SourcePin``), so the verify tests depend on
    neither the planned ``pin`` module nor its walk.
    """
    git("--git-dir", str(source_dir(root, upstream)), "update-ref", pin_ref(sha), sha)
    path = root / "sources" / "sources.json"
    loaded = sources_json(root)
    entries = loaded["sources"]
    assert isinstance(entries, list)
    (entry,) = [e for e in entries if e["path"] == f"sources/{upstream.key}.git"]
    entry["pins"].append(
        {"sha": sha, "pinned_at": "2026-01-01T00:00:00Z", "submodules": [], "unresolved": []}
    )
    path.write_text(json.dumps(loaded), encoding="utf-8")


def corrupt_a_blob(repo: Path) -> str:
    """Overwrite one blob of ``repo`` with bytes git cannot inflate.

    The blob is ``main~1:README.md`` of a ``make_upstream`` history, so
    every commit object (and every pin) stays readable: only ``fsck``
    can tell. Returns the blob's id.

    Since spec 0034 every fetch keeps its objects in a pack
    (``fetch.unpackLimit=1``), so the packs are first moved out of the
    repo and their objects unpacked back in as loose objects (a repo
    whose fetches were unpacked has no packs, and this step is then a
    no-op). With no pack left holding a good copy, the corrupt loose
    blob is the only one git can find.
    """
    pack_dir = repo / "objects" / "pack"
    with tempfile.TemporaryDirectory() as scratch:
        packs = sorted(pack_dir.glob("pack-*.pack")) if pack_dir.is_dir() else []
        for pack in packs:
            for part in pack_dir.glob(f"{pack.stem}.*"):
                part.chmod(0o644)
                shutil.move(str(part), str(Path(scratch) / part.name))
        (pack_dir / "multi-pack-index").unlink(missing_ok=True)
        for pack in packs:
            with (Path(scratch) / pack.name).open("rb") as stream:
                subprocess.run(  # noqa: S603 - argv list, test-only helper
                    [GIT, "--git-dir", str(repo), "unpack-objects", "-q"],
                    stdin=stream,
                    capture_output=True,
                    env=git_env(),
                    timeout=60,
                    check=True,
                )
    blob = git("--git-dir", str(repo), "rev-parse", "main~1:README.md")
    loose = repo / "objects" / blob[:2] / blob[2:]
    assert loose.is_file(), f"expected {blob} as a loose object in {repo}"
    loose.chmod(0o644)
    loose.write_bytes(b"not a zlib stream")
    return blob


def engine_linking_a_missing_commit(tmp_path: Path, root: Path) -> tuple[Upstream, Upstream, str]:
    """An engine whose pinnable commit links a ``ggml`` commit the archive lacks.

    Both repos are declared; ``ggml`` was added before its newest commit,
    so pinning the returned engine commit fetches ``ggml`` again (the
    walk's submodule fetch). Returns ``(engine, ggml, engine_sha)``.
    """
    from git_shapes import gitmodules, make_upstream

    engine = make_upstream(tmp_path, with_history=False)
    ggml = make_upstream(tmp_path, repo="ggml", with_history=False)
    ggml.commit()
    add_upstream(root, ggml.url)
    linked = ggml.commit()
    engine_sha = engine.commit(
        files={
            "README.md": b"engine with a submodule\n",
            ".gitmodules": gitmodules({"ggml": "../ggml.git"}),
        },
        gitlinks={"ggml": linked},
    )
    add_upstream(root, engine.url)
    return engine, ggml, engine_sha


FUTURE = {"from": "a later llm-preserver"}
"""The value of every field a newer tool added (``future_<level>`` keys)."""


def with_future_sources_fields(content: dict) -> dict:
    """``content`` (a ``sources.json`` dict) as a newer, still-readable tool writes it.

    ``schema_version`` 3 with ``min_reader_version`` 2 (spec 0034
    criterion 7), plus an unknown ``future_<level>`` key at every
    nesting level present: the file, each entry, each entry's
    ``last_sync_failure``, each pin, each submodule reference, and each
    unresolved link.
    """
    shaped = copy.deepcopy(content)
    shaped.update(schema_version=3, min_reader_version=2, future_file=FUTURE)
    for entry in shaped["sources"]:
        entry["future_entry"] = FUTURE
        if isinstance(entry.get("last_sync_failure"), dict):
            entry["last_sync_failure"]["future_failure"] = FUTURE
        for stored in entry["pins"]:
            stored["future_pin"] = FUTURE
            for reference in stored["submodules"]:
                reference["future_reference"] = FUTURE
            for link in stored["unresolved"]:
                link["future_link"] = FUTURE
    return shaped


def newer_readable_sources(root: Path) -> dict:
    """Rewrite ``root``'s ``sources.json`` as a newer, still-readable file.

    See :func:`with_future_sources_fields`. Returns what was written.
    """
    shaped = with_future_sources_fields(sources_json(root))
    path = root / "sources" / "sources.json"
    path.write_text(json.dumps(shaped, indent=2) + "\n", encoding="utf-8")
    return shaped


def future_keys(value: object) -> list[str]:
    """Every ``future_*`` key anywhere in a JSON-shaped ``value``."""
    if isinstance(value, dict):
        own = [key for key in value if str(key).startswith("future_")]
        return own + [found for item in value.values() for found in future_keys(item)]
    if isinstance(value, list):
        return [found for item in value for found in future_keys(item)]
    return []


def plant_sync_failure(
    root: Path,
    url: str,
    *,
    at: str,
    error: str,
    synced_at: str | None,
    exit_code: int = 4,
) -> None:
    """Give ``url``'s entry a ``last_sync_failure`` and a ``last_synced_at`` by hand.

    The display tests (spec 0034 criterion 3) need fixed dates; a real
    failed sync stamps the current second, which a same-second ``add``
    cannot be ordered against.
    """
    path = root / "sources" / "sources.json"
    loaded = sources_json(root)
    entries = loaded["sources"]
    assert isinstance(entries, list)
    (entry,) = [e for e in entries if e["url"] == url]
    entry["last_synced_at"] = synced_at
    entry["last_sync_failure"] = {"at": at, "error": error, "exit_code": exit_code}
    path.write_text(json.dumps(loaded, indent=2) + "\n", encoding="utf-8")
