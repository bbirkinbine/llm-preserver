"""``list_sources``: what is declared and kept, read offline (criterion 4).

API pinned here: ``list_sources(root)`` returns a result whose
``sources`` hold, per declared repo, ``url``, ``path`` (absolute),
``added_at`` and ``last_synced_at`` (ISO-8601 UTC), ``last_sync_failure``
(spec 0034: ``{at, error, exit_code}`` or None), ``size_bytes``
(regular files under the repo, symlinks not followed) and ``pins``.
It reads ``sources.json`` and the refs and never contacts the network:
a ``git`` wrapper on ``PATH`` logs and fails any ``fetch`` or
``ls-remote`` and passes everything else to the real git.

Expected red (test-first): ``llm_preserver.sources`` does not exist
(ModuleNotFoundError naming the planned package).
"""

import json
import os
import shutil
from pathlib import Path

import pytest
from git_shapes import GIT, fake_git, make_upstream
from sources_shapes import add_upstream, is_iso_utc, new_archive, source_dir


def list_of(root: Path) -> list[object]:
    from llm_preserver.sources.listing import list_sources

    return list(list_sources(root).sources)  # type: ignore[attr-defined]


def regular_file_bytes(repo: Path) -> int:
    total = 0
    for dirpath, _dirnames, filenames in os.walk(repo, followlinks=False):
        for name in filenames:
            path = Path(dirpath) / name
            if path.is_file() and not path.is_symlink():
                total += path.lstat().st_size
    return total


def test_list_reports_each_declared_repo(tmp_path: Path) -> None:
    root = new_archive(tmp_path)
    upstream = make_upstream(tmp_path)
    add_upstream(root, upstream.url)

    (listed,) = list_of(root)

    repo = source_dir(root, upstream)
    assert listed.url == upstream.url  # type: ignore[attr-defined]
    assert Path(listed.path).resolve() == repo.resolve()  # type: ignore[attr-defined]
    assert is_iso_utc(listed.added_at)  # type: ignore[attr-defined]
    assert is_iso_utc(listed.last_synced_at)  # type: ignore[attr-defined]
    assert listed.size_bytes == regular_file_bytes(repo) > 0  # type: ignore[attr-defined]
    assert list(listed.pins) == []  # type: ignore[attr-defined]
    # Spec 0034 criterion 3: the field is always present, null until a sync fails.
    assert listed.last_sync_failure is None  # type: ignore[attr-defined]
    assert listed.to_dict()["last_sync_failure"] is None  # type: ignore[attr-defined]


def test_list_never_fetches_or_asks_the_remote(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = new_archive(tmp_path)
    upstream = make_upstream(tmp_path)
    add_upstream(root, upstream.url)
    upstream.commit()
    calls = tmp_path / "network-calls.log"
    fake_git(
        tmp_path / "spy-bin",
        'for arg in "$@"; do\n'
        '  case "$arg" in fetch|ls-remote|clone)\n'
        f'    echo "$*" >> {calls}; exit 128;;\n'
        "  esac\n"
        "done\n"
        f'exec {GIT} "$@"',
        version="2.99.0",
    )
    monkeypatch.setenv("PATH", str(tmp_path / "spy-bin"))
    shutil.rmtree(upstream.bare)  # and the remote is gone besides

    (listed,) = list_of(root)

    assert listed.url == upstream.url  # type: ignore[attr-defined]
    assert not calls.exists(), calls.read_text(encoding="utf-8")


def test_an_archive_without_sources_lists_nothing_and_writes_nothing(tmp_path: Path) -> None:
    root = new_archive(tmp_path)

    assert list_of(root) == []
    assert not (root / "sources").exists()


def test_list_reports_undeclared_repo_directories_and_keeps_them(tmp_path: Path) -> None:
    # Criterion 4 (Checkpoint 1 amendment 3): e.g. left by an add
    # interrupted mid-fetch, before its sources.json entry was written.
    from llm_preserver.sources.listing import list_sources

    root = new_archive(tmp_path)
    kept = make_upstream(tmp_path)
    orphan = make_upstream(tmp_path, repo="orphan")
    add_upstream(root, kept.url)
    add_upstream(root, orphan.url)
    sources = root / "sources" / "sources.json"
    data = json.loads(sources.read_text(encoding="utf-8"))
    data["sources"] = [e for e in data["sources"] if not e["path"].endswith("/orphan.git")]
    sources.write_text(json.dumps(data), encoding="utf-8")
    stray = root / "sources" / "other.test" / "someone" / "stray.git"
    stray.mkdir(parents=True)
    (root / "sources" / "other.test" / "someone" / "not-a-repo").mkdir()

    result = list_sources(root)

    assert [s.url for s in result.sources] == [kept.url]  # type: ignore[attr-defined]
    expected = sorted([str(source_dir(root, orphan)), str(stray)])
    assert result.undeclared == expected  # type: ignore[attr-defined]
    assert result.to_dict()["undeclared"] == expected  # type: ignore[attr-defined]
    assert source_dir(root, orphan).is_dir()
    assert stray.is_dir()


def test_an_archive_with_only_declared_repos_has_no_undeclared(tmp_path: Path) -> None:
    from llm_preserver.sources.listing import list_sources

    root = new_archive(tmp_path)
    add_upstream(root, make_upstream(tmp_path).url)

    assert list_sources(root).undeclared == []  # type: ignore[attr-defined]
