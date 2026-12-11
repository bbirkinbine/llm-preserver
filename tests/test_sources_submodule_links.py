"""Reading a commit's submodule links (spec 0031 criterion 3).

API pinned here, in the planned ``llm_preserver.sources.submodules``:

- ``resolve_submodule_url(parent_url, url) -> str``: a ``./`` or
  ``../`` URL resolved against the parent's declared URL; any other URL
  returned unchanged.
- ``submodule_links(repo, sha, parent_url, *, policy=None)`` -> links,
  one per gitlink (mode 160000) in ``sha``'s tree, each with ``path``,
  ``url`` (resolved, userinfo redacted; empty or None when the gitlink
  has no ``.gitmodules`` entry), ``sha`` and ``reason`` (None when the
  link can be fetched, else why not).

``.gitmodules`` is untrusted upstream data. A URL that is not anonymous
``https://<host>/<owner>/<repo>`` under the policy (scp-style, ssh,
http, file, ``ext::``, an option-shaped value, userinfo, a port, a
deeper path) and a gitlink with no ``.gitmodules`` entry are listed
with a reason, never rewritten. These tests read an upstream bare repo
directly under the production HTTPS-only policy, so ``file://`` counts
as unfetchable here; nothing is fetched and no archive is involved.
The closure walk itself is pinned in ``test_sources_submodules.py``.

Expected red (test-first): ``llm_preserver.sources.submodules`` does not
exist (ModuleNotFoundError naming the planned module).
"""

from pathlib import Path

import pytest
from git_shapes import Upstream, gitmodules, make_upstream
from sources_shapes import USERINFO_LEAKS

from llm_preserver.sources.urls import UrlPolicy

PARENT = "https://github.com/acme/engine"
LINK_SHA = "c0" * 20  # a gitlink need not exist anywhere to be listed


def links_of(upstream: Upstream, sha: str) -> dict[str, object]:
    from llm_preserver.sources.submodules import submodule_links

    links = submodule_links(upstream.bare, sha, PARENT, policy=UrlPolicy())
    return {link.path: link for link in links}  # type: ignore[attr-defined]


def one_link_commit(tmp_path: Path, url: str) -> tuple[Upstream, str]:
    """An upstream whose tip has one gitlink, ``dep``, declared at ``url``."""
    upstream = make_upstream(tmp_path, with_history=False)
    sha = upstream.commit(
        files={"README.md": b"engine\n", ".gitmodules": gitmodules({"dep": url})},
        gitlinks={"dep": LINK_SHA},
    )
    return upstream, sha


# Expected values were produced by git itself (git 2.53.0, 2026-12-10):
# a superproject with remote.origin.url set to the parent, a
# .gitmodules holding the relative URL, then `git submodule init` and
# `git config submodule.<name>.url`. Rule source: git-submodule(1),
# https://git-scm.com/docs/git-submodule ("relative URLs ... evaluated
# like relative directories", so a sibling repo is ../foo.git, not
# ./foo.git).
@pytest.mark.parametrize(
    ("parent", "url", "expected"),
    [
        ("https://github.com/ggml-org/llama.cpp", "../ggml", "https://github.com/ggml-org/ggml"),
        (
            "https://github.com/ggml-org/llama.cpp.git",
            "../ggml.git",
            "https://github.com/ggml-org/ggml.git",
        ),
        ("https://github.com/acme/engine", "../../other/lib", "https://github.com/other/lib"),
        ("https://github.com/acme/engine", "./sub", "https://github.com/acme/engine/sub"),
        ("https://github.com/acme/engine", "./../lib", "https://github.com/acme/lib"),
        ("https://github.com/acme/engine/", "../lib", "https://github.com/acme/lib"),
        ("https://github.com/acme/engine", "../../../evil.test/o/r", "https://evil.test/o/r"),
        ("https://github.com/acme/engine", "https://gitlab.com/x/y", "https://gitlab.com/x/y"),
        (
            "file:///base/upstreams/example.test/acme/engine.git",
            "../ggml.git",
            "file:///base/upstreams/example.test/acme/ggml.git",
        ),
    ],
)
def test_relative_submodule_urls_resolve_as_git_resolves_them(
    parent: str, url: str, expected: str
) -> None:
    from llm_preserver.sources.submodules import resolve_submodule_url

    assert resolve_submodule_url(parent, url) == expected


def test_links_come_from_gitlinks_with_urls_from_gitmodules(tmp_path: Path) -> None:
    upstream = make_upstream(tmp_path, with_history=False)
    entries = {
        "ggml": "../ggml",
        "vendor/lib": "https://gitlab.com/acme/lib.git",
        "stale": "https://github.com/acme/stale",  # in .gitmodules, no gitlink
    }
    sha = upstream.commit(
        files={"README.md": b"engine\n", ".gitmodules": gitmodules(entries)},
        gitlinks={"ggml": "a1" * 20, "vendor/lib": "b2" * 20},
    )

    links = links_of(upstream, sha)

    assert set(links) == {"ggml", "vendor/lib"}
    ggml, lib = links["ggml"], links["vendor/lib"]
    assert (ggml.url, ggml.sha, ggml.reason) == ("https://github.com/acme/ggml", "a1" * 20, None)  # type: ignore[attr-defined]
    assert (lib.url, lib.sha, lib.reason) == ("https://gitlab.com/acme/lib.git", "b2" * 20, None)  # type: ignore[attr-defined]


def test_a_commit_without_gitlinks_has_no_links(tmp_path: Path) -> None:
    upstream = make_upstream(tmp_path)
    tip = upstream.tip("main")
    assert tip is not None

    assert links_of(upstream, tip) == {}


@pytest.mark.parametrize(
    ("url", "named"),
    [
        ("git@github.com:acme/lib.git", None),  # scp-style
        ("ssh://git@github.com/acme/lib.git", None),
        ("http://github.com/acme/lib", None),
        ("file:///srv/git/acme/lib.git", None),
        ("ext::sh -c touch% /tmp/pwned", None),
        ("--upload-pack=touch /tmp/pwned", None),  # option-shaped
        ("https://github.com:8443/acme/lib", "port"),
        ("https://gitlab.com/group/subgroup/lib", "path"),
        ("./nested", "path"),  # resolves one level below the parent repo
    ],
)
def test_a_submodule_url_this_tool_will_not_fetch_is_listed_with_a_reason(
    tmp_path: Path, url: str, named: str | None
) -> None:
    upstream, sha = one_link_commit(tmp_path, url)

    link = links_of(upstream, sha)["dep"]

    assert link.sha == LINK_SHA  # type: ignore[attr-defined]
    reason = link.reason  # type: ignore[attr-defined]
    assert isinstance(reason, str)
    assert reason.strip()
    if named is not None:
        assert named in reason.lower()


@pytest.mark.parametrize(("url", "secrets"), USERINFO_LEAKS)
def test_a_submodule_url_with_userinfo_is_unfetchable_and_never_echoed(
    tmp_path: Path, url: str, secrets: list[str]
) -> None:
    upstream, sha = one_link_commit(tmp_path, url)

    link = links_of(upstream, sha)["dep"]

    reason = link.reason  # type: ignore[attr-defined]
    assert isinstance(reason, str)
    assert reason.strip()
    for secret in secrets:
        assert secret not in str(link.url)  # type: ignore[attr-defined]
        assert secret not in reason


def test_a_gitlink_missing_from_gitmodules_is_listed_with_a_reason(tmp_path: Path) -> None:
    upstream = make_upstream(tmp_path, with_history=False)
    sha = upstream.commit(files={"README.md": b"engine\n"}, gitlinks={"orphan": LINK_SHA})

    link = links_of(upstream, sha)["orphan"]

    assert link.sha == LINK_SHA  # type: ignore[attr-defined]
    assert not link.url  # type: ignore[attr-defined]
    assert ".gitmodules" in str(link.reason)  # type: ignore[attr-defined]
