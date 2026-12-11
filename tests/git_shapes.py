"""Local git upstreams for the engine-source tests (spec 0031).

Plain helpers, no fixtures, and no ``llm_preserver`` import at module
level (the ``*_shapes.py`` convention), so a test that does not need a
planned module fails on its own assertion, never at collection.

Every upstream is a bare repo under ``tmp_path``; the tests never touch
the network. Commits are built with plumbing (``hash-object``, a
throwaway index, ``write-tree``, ``commit-tree``) so no working tree is
needed and a gitlink is one more index entry (mode 160000). The git
environment here is the *test's* own, isolated from the developer's
config: no global or system config, a fixed author and committer, and
``init -b main``. It is deliberately separate from the product's runner,
which the tests check rather than share.

URLs: an upstream lives at ``<base>/upstreams/<host>/<owner>/<repo>.git``
and is addressed as a ``file://`` URL. The product's ``UrlPolicy`` seam
admits ``file://`` in tests and takes the last three path segments as
``<host>/<owner>/<repo>``, so the archive layout under test is the same
``sources/<host>/<owner>/<repo>.git`` an HTTPS URL produces.
"""

import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

GIT = shutil.which("git") or "git"
HOST = "example.test"
OWNER = "acme"
REPO = "engine"
FIXED_DATE = "2026-01-01T00:00:00+00:00"


def git_env() -> dict[str, str]:
    """An isolated environment for the test's own git calls."""
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith("GIT_") and key not in {"HOME", "XDG_CONFIG_HOME"}
    }
    env.update(
        GIT_CONFIG_GLOBAL=os.devnull,
        GIT_CONFIG_NOSYSTEM="1",
        GIT_TERMINAL_PROMPT="0",
        GIT_AUTHOR_NAME="Upstream Author",
        GIT_AUTHOR_EMAIL="author@example.test",
        GIT_AUTHOR_DATE=FIXED_DATE,
        GIT_COMMITTER_NAME="Upstream Author",
        GIT_COMMITTER_EMAIL="author@example.test",
        GIT_COMMITTER_DATE=FIXED_DATE,
        LC_ALL="C",
    )
    return env


def git(*args: str, input_text: str | None = None, extra_env: dict[str, str] | None = None) -> str:
    """Run the test's own git and return stripped stdout; raise on failure."""
    env = git_env()
    if extra_env:
        env.update(extra_env)
    completed = subprocess.run(  # noqa: S603 - argv list, test-only helper
        [GIT, *args],
        input=input_text,
        capture_output=True,
        text=True,
        env=env,
        timeout=60,
        check=False,
    )
    if completed.returncode != 0:
        raise AssertionError(f"test git {args!r} failed: {completed.stderr.strip()}")
    return completed.stdout.strip()


def refs_of(repo: Path) -> dict[str, str]:
    """Every ref in ``repo`` as ``{refname: object id}``."""
    out = git("--git-dir", str(repo), "for-each-ref", "--format=%(refname) %(objectname)")
    pairs = (line.split(" ", 1) for line in out.splitlines() if line)
    return {name: oid for name, oid in pairs}


def config_value(repo: Path, key: str) -> str:
    """One key from ``repo``'s own config file (not the effective config)."""
    return git("config", "--file", str(repo / "config"), "--get", key)


def has_commit(repo: Path, sha: str) -> bool:
    """True when ``sha`` names a commit object present in ``repo``."""
    try:
        git("--git-dir", str(repo), "cat-file", "-e", f"{sha}^{{commit}}")
    except AssertionError:
        return False
    return True


@dataclass
class Upstream:
    """A local bare repo standing in for a remote engine repo."""

    bare: Path
    host: str
    owner: str
    repo: str
    _counter: int = 0

    @property
    def url(self) -> str:
        """The ``file://`` URL a source declaration uses."""
        return self.bare.as_uri()

    @property
    def key(self) -> str:
        """The layout key the archive files this upstream under."""
        return f"{self.host.lower()}/{self.owner}/{self.repo}"

    def commit(
        self,
        branch: str = "main",
        files: dict[str, bytes] | None = None,
        gitlinks: dict[str, str] | None = None,
        message: str | None = None,
    ) -> str:
        """Add a commit on ``branch`` (parent = its current tip); return its SHA."""
        self._counter += 1
        # Content names the repo, so two upstreams never share a commit
        # id and a fetch from the wrong one cannot pass by coincidence.
        default = f"{self.host}/{self.owner}/{self.repo} rev {self._counter}\n"
        contents = files if files is not None else {"README.md": default.encode()}
        tree = self._write_tree(contents, gitlinks or {})
        args = ["--git-dir", str(self.bare), "commit-tree", tree]
        parent = self.tip(branch)
        if parent is not None:
            args += ["-p", parent]
        args += ["-m", message or f"commit {self._counter} on {branch}"]
        sha = git(*args)
        git("--git-dir", str(self.bare), "update-ref", f"refs/heads/{branch}", sha)
        return sha

    def tip(self, branch: str) -> str | None:
        """The SHA ``branch`` points at, or None when it does not exist."""
        return refs_of(self.bare).get(f"refs/heads/{branch}")

    def branch(self, name: str, sha: str) -> None:
        """Point branch ``name`` at ``sha`` (create or force-move)."""
        git("--git-dir", str(self.bare), "update-ref", f"refs/heads/{name}", sha)

    def delete_branch(self, name: str) -> None:
        """Delete branch ``name`` upstream."""
        git("--git-dir", str(self.bare), "update-ref", "-d", f"refs/heads/{name}")

    def tag(self, name: str, sha: str, annotated: bool = False) -> str:
        """Create tag ``name`` at ``sha``; return what ``refs/tags/<name>`` points at."""
        if annotated:
            git("--git-dir", str(self.bare), "tag", "-a", "-m", f"tag {name}", name, sha)
        else:
            git("--git-dir", str(self.bare), "update-ref", f"refs/tags/{name}", sha)
        return refs_of(self.bare)[f"refs/tags/{name}"]

    def _write_tree(self, files: dict[str, bytes], gitlinks: dict[str, str]) -> str:
        with tempfile.TemporaryDirectory() as scratch:
            index_env = {"GIT_INDEX_FILE": str(Path(scratch) / "index")}
            for path, content in files.items():
                blob = git(
                    "--git-dir",
                    str(self.bare),
                    "hash-object",
                    "-w",
                    "--stdin",
                    input_text=content.decode("utf-8"),
                )
                self._add_entry(f"100644,{blob},{path}", index_env)
            for path, sha in gitlinks.items():
                self._add_entry(f"160000,{sha},{path}", index_env)
            return git("--git-dir", str(self.bare), "write-tree", extra_env=index_env)

    def _add_entry(self, cacheinfo: str, index_env: dict[str, str]) -> None:
        git(
            "--git-dir",
            str(self.bare),
            "update-index",
            "--add",
            "--cacheinfo",
            cacheinfo,
            extra_env=index_env,
        )


def gitmodules(entries: dict[str, str]) -> bytes:
    """A ``.gitmodules`` blob with one submodule per ``{path: url}``.

    Written by the test's own ``git config --file``, so any URL (quotes,
    spaces, '@') is escaped the way git itself would write it. Each
    submodule's name is its path.
    """
    with tempfile.TemporaryDirectory() as scratch:
        target = Path(scratch) / "gitmodules"
        target.touch()
        for path, url in entries.items():
            for key, value in (("path", path), ("url", url)):
                # --end-of-options: a hostile value may start with '-'.
                git(
                    "config",
                    "--file",
                    str(target),
                    "--end-of-options",
                    f"submodule.{path}.{key}",
                    value,
                )
        return target.read_bytes()


def make_upstream(
    base: Path,
    host: str = HOST,
    owner: str = OWNER,
    repo: str = REPO,
    *,
    with_history: bool = True,
) -> Upstream:
    """Create a bare upstream at ``base/upstreams/<host>/<owner>/<repo>.git``.

    With ``with_history`` (the default) it carries ``main`` with two
    commits, a ``feature`` branch, a lightweight tag ``v1`` and an
    annotated tag ``v1-annotated`` — every branch and tag shape a fetch
    must carry over.
    """
    bare = base / "upstreams" / host / owner / f"{repo}.git"
    bare.parent.mkdir(parents=True, exist_ok=True)
    git("init", "--bare", "-b", "main", str(bare))
    upstream = Upstream(bare=bare, host=host, owner=owner, repo=repo)
    if with_history:
        first = upstream.commit()
        upstream.commit()
        upstream.branch("feature", first)
        upstream.tag("v1", first)
        upstream.tag("v1-annotated", first, annotated=True)
    return upstream


def fake_git(bin_dir: Path, body: str, version: str = "2.99.0") -> Path:
    """Install a fake ``git`` on ``bin_dir`` that answers ``version`` itself.

    Any invocation whose arguments include ``version`` / ``--version``
    prints ``git version <version>``; everything else runs ``body`` (a
    POSIX sh fragment using only absolute paths: the runner hands its
    child no ``PATH``).
    """
    bin_dir.mkdir(parents=True, exist_ok=True)
    script = bin_dir / "git"
    script.write_text(
        "#!/bin/sh\n"
        'for arg in "$@"; do\n'
        '  if [ "$arg" = "version" ] || [ "$arg" = "--version" ]; then\n'
        f'    echo "git version {version}"; exit 0\n'
        "  fi\n"
        "done\n"
        f"{body}\n",
        encoding="utf-8",
    )
    script.chmod(0o755)
    return script
