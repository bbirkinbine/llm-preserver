"""A deep submodule closure pins without exhausting Python's stack (spec 0031 3).

The closure walk follows gitlinks into gitlinks. Upstream data decides
how deep that goes, so the walk must not recurse once per level: a
chain deeper than the recursion limit would raise ``RecursionError``,
which no envelope catches, and leave pin refs with nothing recorded in
``sources.json``.

The chain is one upstream whose commit N gitlinks its own commit N-1
(``.gitmodules`` points ``sub`` at the repo itself), built in a single
``git fast-import`` run. Walking ~1200 levels for real is slow (several
git calls per level), so the test lowers the recursion limit instead:
to the current stack depth plus a headroom far smaller than the chain
and far larger than one level of the walk needs, restoring it after.
"""

import sys
from pathlib import Path

from git_shapes import git, make_upstream
from sources_shapes import add_upstream, new_archive, pin, pin_ref, source_dir, sources_json

from llm_preserver.sources.errors import SourceError

LEVELS = 260
HEADROOM = 200  # frames above the test's own depth; one walk level needs far fewer


def stack_depth() -> int:
    """How many Python frames are live at the caller."""
    depth = 0
    frame = sys._getframe(1)
    while frame is not None:
        depth += 1
        frame = frame.f_back  # type: ignore[assignment]
    return depth


def self_chain(bare: Path, url: str, levels: int) -> list[str]:
    """Commits 0..levels on ``main``, each N >= 1 gitlinking N-1 at ``sub``.

    Returns the commit SHAs, oldest first.
    """
    gitmodules = f'[submodule "sub"]\n\tpath = sub\n\turl = {url}\n'.encode()
    readme = b"deep chain\n"
    parts = [b"blob\nmark :1\n", b"data %d\n" % len(readme), readme, b"\n"]
    parts += [b"blob\nmark :2\n", b"data %d\n" % len(gitmodules), gitmodules, b"\n"]
    for level in range(levels + 1):
        mark = 10 + level
        message = f"level {level}\n".encode()
        parts += [
            b"commit refs/heads/main\n",
            b"mark :%d\n" % mark,
            b"committer Upstream Author <author@example.test> 1767225600 +0000\n",
            b"data %d\n" % len(message),
            message,
        ]
        if level == 0:
            parts.append(b"M 100644 :1 README.md\n")
        else:
            parts += [b"M 100644 :2 .gitmodules\n", b"M 160000 :%d sub\n" % (mark - 1)]
        parts.append(b"\n")
    git("--git-dir", str(bare), "fast-import", "--quiet", input_text=b"".join(parts).decode())
    return list(reversed(git("--git-dir", str(bare), "rev-list", "main").splitlines()))


def test_a_closure_deeper_than_the_recursion_limit_pins_every_level(tmp_path: Path) -> None:
    archive = new_archive(tmp_path)
    upstream = make_upstream(tmp_path, with_history=False)
    chain = self_chain(upstream.bare, upstream.url, LEVELS)
    assert len(chain) == LEVELS + 1
    add_upstream(archive, upstream.url)
    original = sys.getrecursionlimit()
    limit = stack_depth() + HEADROOM
    assert limit < original, "the lowered limit must bind tighter than the default"
    assert LEVELS > HEADROOM, "the chain must be deeper than the limit allows recursion"

    sys.setrecursionlimit(limit)
    try:
        result = pin(archive, upstream.url, chain[-1])
    except (RecursionError, SourceError) as exc:  # pragma: no cover - the failure being guarded
        raise AssertionError(f"the walk failed: {type(exc).__name__}: {exc}") from exc
    finally:
        sys.setrecursionlimit(original)

    assert (result.complete, result.exit_code) == (True, 0), result.unfetchable  # type: ignore[attr-defined]
    assert {p.sha for p in result.pinned} == set(chain)  # type: ignore[attr-defined]
    refs = git(
        "--git-dir", str(source_dir(archive, upstream)), "for-each-ref", "refs/llm-preserver/"
    )
    assert len(refs.splitlines()) == len(chain)
    assert all(pin_ref(sha) in refs for sha in chain)
    (entry,) = sources_json(archive)["sources"]
    stored = {p["sha"]: p for p in entry["pins"]}
    assert set(stored) == set(chain)
    assert stored[chain[0]]["submodules"] == []
    for parent, child in zip(chain[1:], chain[:-1], strict=True):
        assert [ref["pin"] for ref in stored[parent]["submodules"]] == [child]
        assert stored[parent]["unresolved"] == []
