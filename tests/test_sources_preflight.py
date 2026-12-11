"""``add`` preflights before any write (spec 0031 criterion 1, Checkpoint 1).

Before the marker bump and before any directory exists, ``add`` checks
that a usable ``git`` exists and runs a read-only ``git ls-remote``
against the URL. A missing git (exit 3), a 404 (exit 4), or an
unreachable host (exit 3, criterion 9b) fails there with the archive
byte-for-byte unchanged: marker bytes the same, no ``sources/``.
"""

from pathlib import Path

import pytest
from git_shapes import fake_git, make_upstream
from sources_shapes import add_upstream, new_archive

MARKER_TWO = {"tool": "llm-preserver", "schema_version": 2}


def snapshot(root: Path) -> dict[str, bytes]:
    """Every file under ``root`` with its bytes (directories by their files)."""
    return {
        str(path.relative_to(root)): path.read_bytes()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def refused_add(root: Path, url: str) -> int:
    from llm_preserver.sources.errors import SourceError

    with pytest.raises(SourceError) as info:
        add_upstream(root, url)
    code: int = info.value.exit_code  # type: ignore[attr-defined]
    return code


def assert_untouched(root: Path, before: dict[str, bytes]) -> None:
    assert snapshot(root) == before
    assert not (root / "sources").exists()


def test_a_missing_git_writes_nothing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = new_archive(tmp_path, MARKER_TWO)
    url = make_upstream(tmp_path).url
    before = snapshot(root)
    (tmp_path / "empty-bin").mkdir()
    monkeypatch.setenv("PATH", str(tmp_path / "empty-bin"))

    assert refused_add(root, url) == 3
    assert_untouched(root, before)


def test_a_too_old_git_writes_nothing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = new_archive(tmp_path, MARKER_TWO)
    url = make_upstream(tmp_path).url
    before = snapshot(root)
    fake_git(tmp_path / "bin", "exit 0", version="2.0.0")
    monkeypatch.setenv("PATH", str(tmp_path / "bin"))

    assert refused_add(root, url) == 3
    assert_untouched(root, before)


def test_a_url_with_no_repo_behind_it_writes_nothing(tmp_path: Path) -> None:
    root = new_archive(tmp_path, MARKER_TWO)
    typo = (tmp_path / "upstreams" / "example.test" / "acme" / "engnie.git").as_uri()
    before = snapshot(root)

    assert refused_add(root, typo) == 4
    assert_untouched(root, before)


@pytest.mark.parametrize(
    ("stderr", "exit_code"),
    [
        (
            "fatal: unable to access 'https://example.test/acme/engine/': "
            "Could not resolve host: example.test",
            3,
        ),
        ("fatal: repository 'https://example.test/acme/engine/' not found", 4),
    ],
)
def test_ls_remote_failures_map_to_their_fault_domain_and_write_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, stderr: str, exit_code: int
) -> None:
    root = new_archive(tmp_path, MARKER_TWO)
    calls = tmp_path / "calls.log"
    fake_git(
        tmp_path / "bin",
        f'echo "$*" >> {calls}\n'
        f'case " $* " in *" ls-remote "*) echo "{stderr}" >&2; exit 128;; esac\nexit 0',
    )
    monkeypatch.setenv("PATH", str(tmp_path / "bin"))
    url = (tmp_path / "upstreams" / "example.test" / "acme" / "engine.git").as_uri()
    before = snapshot(root)

    assert refused_add(root, url) == exit_code
    assert_untouched(root, before)
    # ls-remote was the only git call: no init, no fetch.
    logged = calls.read_text(encoding="utf-8").splitlines()
    assert logged
    assert all("ls-remote" in line for line in logged), logged


def test_a_good_url_still_adds(tmp_path: Path) -> None:
    root = new_archive(tmp_path, MARKER_TWO)
    upstream = make_upstream(tmp_path)

    result = add_upstream(root, upstream.url)

    assert result.changed is True  # type: ignore[attr-defined]
