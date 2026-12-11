"""Review findings on ``sources`` pass 1, pinned at the library level (spec 0031).

- ``sync`` re-checks each stored URL against its stored path before
  fetching: a hand-edited ``sources.json`` cannot point a declared repo
  at another upstream or at a URL the tool would refuse (criteria 1, 9a).
- Every directory from ``<archive>/sources`` down to a repo is a real
  directory: a symlinked ``sources/<host>`` cannot steer a write or a
  walk outside the archive.
- A failed fetch relays git's ``fatal:``/``error:`` line, not trailing
  advice, and maps it to exit 3 (host unreachable) or 4 (criterion 9b).
- The fetch never auto-follows tags (``--no-tags``): an upstream tag in
  the tool's namespace must not arrive that way.
"""

import json
from pathlib import Path

import pytest
from git_shapes import Upstream, fake_git, has_commit, make_upstream
from sources_shapes import add_upstream, new_archive, source_dir, sync


@pytest.fixture
def archive(tmp_path: Path) -> Path:
    return new_archive(tmp_path)


def rewrite_url(archive: Path, url: str) -> None:
    """Hand-edit the first ``sources.json`` entry's ``url``."""
    path = archive / "sources" / "sources.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["sources"][0]["url"] = url
    path.write_text(json.dumps(data), encoding="utf-8")


def symlink_host_dir(archive: Path, upstream: Upstream, outside: Path) -> None:
    """Replace ``sources/<host>`` with a symlink to ``outside``."""
    host_dir = archive / "sources" / upstream.host.lower()
    if host_dir.exists():
        host_dir.rename(outside)
    else:
        outside.mkdir()
    host_dir.parent.mkdir(parents=True, exist_ok=True)
    host_dir.symlink_to(outside, target_is_directory=True)


@pytest.mark.parametrize("kind", ["another-repo", "refused-scheme", "userinfo"])
def test_sync_refuses_a_stored_url_that_does_not_match_its_path(
    archive: Path, tmp_path: Path, kind: str
) -> None:
    upstream = make_upstream(tmp_path)
    add_upstream(archive, upstream.url)
    impostor = make_upstream(tmp_path, repo="impostor")
    impostor_tip = impostor.commit(branch="evil")
    ran = tmp_path / "ext-ran"
    url = {
        "another-repo": impostor.url,
        "refused-scheme": f"ext::/usr/bin/touch {ran}",
        "userinfo": "https://alice:s3cret@example.test/acme/engine",
    }[kind]
    rewrite_url(archive, url)

    result = sync(archive)

    (repo,) = result.repos  # type: ignore[attr-defined]
    assert repo.exit_code == 1, repo.error
    assert result.exit_code == 1  # type: ignore[attr-defined]
    assert repo.error
    assert "s3cret" not in repo.error
    assert not has_commit(source_dir(archive, upstream), impostor_tip)
    assert not ran.exists()


def test_add_refuses_a_symlinked_host_directory(archive: Path, tmp_path: Path) -> None:
    from llm_preserver.sources.errors import SourceError

    upstream = make_upstream(tmp_path)
    outside = tmp_path / "outside"
    symlink_host_dir(archive, upstream, outside)

    with pytest.raises(SourceError) as info:
        add_upstream(archive, upstream.url)

    assert info.value.exit_code == 1  # type: ignore[attr-defined]
    assert "symlink" in str(info.value)
    assert list(outside.iterdir()) == []


def test_sync_refuses_a_symlinked_host_directory(archive: Path, tmp_path: Path) -> None:
    upstream = make_upstream(tmp_path)
    add_upstream(archive, upstream.url)
    new_tip = upstream.commit()
    outside = tmp_path / "outside"
    symlink_host_dir(archive, upstream, outside)

    result = sync(archive)

    (repo,) = result.repos  # type: ignore[attr-defined]
    assert repo.exit_code == 1, repo.error
    assert "symlink" in repo.error
    assert not has_commit(outside / upstream.owner / f"{upstream.repo}.git", new_tip)


def test_list_refuses_a_symlinked_host_directory(archive: Path, tmp_path: Path) -> None:
    from llm_preserver.sources.errors import SourceError
    from llm_preserver.sources.listing import list_sources

    upstream = make_upstream(tmp_path)
    add_upstream(archive, upstream.url)
    symlink_host_dir(archive, upstream, tmp_path / "outside")

    with pytest.raises(SourceError) as info:
        list_sources(archive)

    assert info.value.exit_code == 1  # type: ignore[attr-defined]
    assert "symlink" in str(info.value)


def test_a_fetch_failure_relays_the_fatal_line_not_the_advice() -> None:
    from llm_preserver.sources.refs import fetch_failure

    stderr = (
        "fatal: repository 'https://example.test/acme/engine/' not found\n"
        "hint: check the URL and your access rights\n\n"
    )

    error = fetch_failure("https://example.test/acme/engine", stderr)

    assert "repository 'https://example.test/acme/engine/' not found" in str(error)
    assert "hint" not in str(error)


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
def test_a_fetch_failure_maps_to_its_fault_domain(
    archive: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, stderr: str, exit_code: int
) -> None:
    from llm_preserver.sources.errors import SourceError

    fake_git(
        tmp_path / "bin",
        f'case " $* " in *" fetch "*) echo "{stderr}" >&2; exit 128;; esac\nexit 0',
    )
    monkeypatch.setenv("PATH", str(tmp_path / "bin"))
    url = (tmp_path / "upstreams" / "example.test" / "acme" / "engine.git").as_uri()

    with pytest.raises(SourceError) as info:
        add_upstream(archive, url)

    assert info.value.exit_code == exit_code  # type: ignore[attr-defined]


def test_the_fetch_never_auto_follows_tags(
    archive: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from llm_preserver.sources import refs

    calls: list[list[str]] = []
    real = refs.run_network_git

    def spy(args: list[str], **kwargs: object) -> object:
        calls.append(list(args))
        return real(args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(refs, "run_network_git", spy)

    add_upstream(archive, make_upstream(tmp_path).url)

    fetches = [args for args in calls if "fetch" in args]
    assert fetches
    assert all("--no-tags" in args for args in fetches)
