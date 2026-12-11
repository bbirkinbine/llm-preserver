"""Archive-side helpers for the engine-source tests (spec 0031).

Companion to ``git_shapes`` (which builds the upstreams): markers, the
archive under test, the test ``file://`` ``UrlPolicy``, and thin calls
into the planned ``llm_preserver.sources`` API. Every product import is
lazy, inside the helper, so collection never depends on the planned
modules existing (the ``*_shapes.py`` convention).
"""

import json
from pathlib import Path

from git_shapes import Upstream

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
