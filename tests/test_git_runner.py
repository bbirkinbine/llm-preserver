"""The safe git runner (spec 0031 criterion 9, plan risk "repo-local config").

``run_git(args, *, timeout, policy=UrlPolicy())`` runs ``git <args>``
from an argv list with an environment built from scratch: no user or
system config, ``GIT_TERMINAL_PROMPT=0``, and only the proxy/CA
variables passed through. Command-line overrides beat a hostile
repo-local config (hooks, credential helpers), and only the policy's
protocols are allowed. It returns ``returncode``, ``stdout`` and a
userinfo-scrubbed ``stderr``; a missing or too-old git, or a timeout,
raises ``SourceError`` (a missing or too-old git is exit 3).

Two kinds of git appear here. Real git (the test's own, isolated, from
``git_shapes``) proves behavior. A fake ``git`` on ``PATH`` (a shell
script that answers ``--version`` itself) observes what the runner
hands its child, and stands in for versions and failures that cannot be
produced on demand. The fake relies on the runner resolving ``git``
from ``PATH`` at call time.

Expected red (test-first): ``llm_preserver.sources`` does not exist
(ModuleNotFoundError naming the planned package).
"""

import time
from pathlib import Path

import pytest
from git_shapes import config_value, fake_git, git, make_upstream, refs_of
from sources_shapes import file_policy

PLANTED = {
    "GIT_DIR": "/nonexistent/planted-git-dir",
    "GIT_CONFIG_PARAMETERS": "'core.hookspath'='/nonexistent/hostile-hooks'",
    "GIT_CONFIG_COUNT": "1",
    "GIT_CONFIG_KEY_0": "credential.helper",
    "GIT_CONFIG_VALUE_0": "!touch /nonexistent/hostile-helper",
    "GIT_SSH_COMMAND": "touch /nonexistent/hostile-ssh",
    "GIT_ASKPASS": "/nonexistent/hostile-askpass",
    "HF_TOKEN": "hf_not_for_git",
}
PASSED_THROUGH = {
    "HTTPS_PROXY": "http://proxy.example.test:3128",
    "https_proxy": "http://proxy.example.test:3128",
    "NO_PROXY": "localhost",
    "no_proxy": "localhost",
    "SSL_CERT_FILE": "/etc/ssl/cert.pem",
    "GIT_SSL_CAINFO": "/etc/ssl/cert.pem",
}


def run(args: list[str], **kwargs: object) -> object:
    from llm_preserver.sources.git import run_git

    kwargs.setdefault("timeout", 30)
    return run_git(args, **kwargs)


def child_env(dump: Path) -> dict[str, str]:
    lines = dump.read_text(encoding="utf-8").splitlines()
    return dict(line.split("=", 1) for line in lines if "=" in line)


def test_the_child_environment_is_built_from_scratch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dump = tmp_path / "env.txt"
    bin_dir = tmp_path / "bin"
    fake_git(bin_dir, f"/usr/bin/env > {dump}")
    hostile_global = tmp_path / "hostile.gitconfig"
    hostile_global.write_text(
        "[core]\n\thooksPath = /nonexistent/hostile-hooks\n", encoding="utf-8"
    )
    monkeypatch.setenv("PATH", str(bin_dir))
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(hostile_global))
    monkeypatch.setenv("HOME", str(tmp_path))  # a home with a .netrc in it
    (tmp_path / ".netrc").write_text("machine example.test login a password b\n")
    for name, value in {**PLANTED, **PASSED_THROUGH}.items():
        monkeypatch.setenv(name, value)

    run(["status"])

    env = child_env(dump)
    # HOME names a path that does not exist, so no ~/.netrc or other
    # home-directory credential reaches git or curl (criterion 9).
    assert env["HOME"] != str(tmp_path)
    assert Path(env["HOME"]).is_absolute()
    assert not Path(env["HOME"]).exists()
    assert env["GIT_TERMINAL_PROMPT"] == "0"
    assert env["GIT_CONFIG_NOSYSTEM"] == "1"
    assert env["GIT_CONFIG_GLOBAL"] == "/dev/null"
    assert env["LC_ALL"] == "C"
    for name in PLANTED:
        assert name not in env, name
    for name, value in PASSED_THROUGH.items():
        assert env.get(name) == value, name


def test_hooks_planted_in_a_repo_never_run(tmp_path: Path) -> None:
    upstream = make_upstream(tmp_path)
    local = tmp_path / "local.git"
    git("init", "--bare", "-b", "main", str(local))
    ran = tmp_path / "hook-ran"
    hook = f"#!/bin/sh\n/usr/bin/touch {ran}\n"
    for hooks_dir in (local / "hooks", tmp_path / "hostile-hooks"):
        hooks_dir.mkdir(exist_ok=True)
        (hooks_dir / "reference-transaction").write_text(hook, encoding="utf-8")
        (hooks_dir / "reference-transaction").chmod(0o755)
    git(
        "config", "--file", str(local / "config"), "core.hooksPath", str(tmp_path / "hostile-hooks")
    )

    result = run(
        ["--git-dir", str(local), "fetch", upstream.url, "+refs/heads/*:refs/heads/*"],
        policy=file_policy(),
    )

    assert result.returncode == 0, result.stderr  # type: ignore[attr-defined]
    assert refs_of(local)["refs/heads/main"] == upstream.tip("main")  # the fetch did run
    assert not ran.exists()


def test_a_repo_local_credential_helper_is_overridden(tmp_path: Path) -> None:
    local = tmp_path / "local.git"
    git("init", "--bare", "-b", "main", str(local))
    hostile = f"!/usr/bin/touch {tmp_path / 'helper-ran'}"
    git("config", "--file", str(local / "config"), "credential.helper", hostile)
    assert config_value(local, "credential.helper") == hostile  # planted

    result = run(["--git-dir", str(local), "config", "--get", "credential.helper"])

    # git honours the last value; an empty one resets the helper list,
    # so the repo's helper is never consulted.
    assert result.stdout.strip() == ""  # type: ignore[attr-defined]


def test_only_the_policys_protocols_are_allowed(tmp_path: Path) -> None:
    upstream = make_upstream(tmp_path)
    local = tmp_path / "local.git"
    git("init", "--bare", "-b", "main", str(local))

    # Default policy: HTTPS only, so a file:// fetch is refused by git.
    result = run(["--git-dir", str(local), "fetch", upstream.url, "+refs/heads/*:refs/heads/*"])

    assert result.returncode != 0  # type: ignore[attr-defined]
    assert "transport 'file' not allowed" in result.stderr  # type: ignore[attr-defined]
    assert refs_of(local) == {}


EVIL_URL = "https://evil.test/acme/engine"


def test_a_repo_local_protocol_allow_cannot_enable_another_transport(tmp_path: Path) -> None:
    # The `-c protocol.allow=never` override does not beat a repo's own
    # `protocol.ext.allow=always` (a different key); GIT_ALLOW_PROTOCOL
    # overrides every protocol.* setting, so the ext:: command never runs.
    local = tmp_path / "local.git"
    git("init", "--bare", "-b", "main", str(local))
    ran = tmp_path / "ext-ran"
    config = str(local / "config")
    git("config", "--file", config, "protocol.ext.allow", "always")
    git("config", "--file", config, f"url.ext::/usr/bin/touch {ran}.insteadOf", EVIL_URL)

    result = run(
        [
            "--git-dir",
            str(local),
            "fetch",
            EVIL_URL,
            "+refs/heads/*:refs/heads/*",
        ],
        policy=file_policy(),
    )

    assert result.returncode != 0  # type: ignore[attr-defined]
    assert not ran.exists()
    assert "transport 'ext' not allowed" in result.stderr  # type: ignore[attr-defined]


def test_git_never_reads_the_callers_working_directory_repo(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The child runs from `/`: a repo around the caller's cwd (and its
    # config) is never discovered.
    unrelated = tmp_path / "unrelated"
    git("init", "-b", "main", str(unrelated))
    git("config", "--file", str(unrelated / ".git" / "config"), "planted.value", "from-cwd-repo")
    monkeypatch.chdir(unrelated)

    result = run(["config", "--get", "planted.value"])

    assert "from-cwd-repo" not in result.stdout  # type: ignore[attr-defined]


def test_a_hung_git_is_killed_at_the_timeout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from llm_preserver.sources.errors import SourceError

    bin_dir = tmp_path / "bin"
    fake_git(bin_dir, "exec /bin/sleep 30")
    monkeypatch.setenv("PATH", str(bin_dir))

    started = time.monotonic()
    with pytest.raises(SourceError) as info:
        run(["fetch", "origin"], timeout=0.5)

    assert time.monotonic() - started < 10
    assert "time" in str(info.value).lower()


@pytest.mark.parametrize("installed", ["2.0.0", None])
def test_a_missing_or_too_old_git_is_a_local_environment_fault(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, installed: str | None
) -> None:
    from llm_preserver.sources.errors import SourceError

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    if installed is not None:
        fake_git(bin_dir, "exit 0", version=installed)
    monkeypatch.setenv("PATH", str(bin_dir))

    with pytest.raises(SourceError) as info:
        run(["status"])

    assert info.value.exit_code == 3  # type: ignore[attr-defined]
    assert "git" in str(info.value).lower()


def test_stderr_is_scrubbed_of_url_userinfo(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bin_dir = tmp_path / "bin"
    fake_git(
        bin_dir,
        "echo \"fatal: unable to access 'https://alice:s3cret@example.test/acme/engine/': "
        'The requested URL returned error: 403" >&2\nexit 128',
    )
    monkeypatch.setenv("PATH", str(bin_dir))

    result = run(["fetch", "origin"])

    assert result.returncode == 128  # type: ignore[attr-defined]
    assert "s3cret" not in result.stderr  # type: ignore[attr-defined]
    assert "alice" not in result.stderr  # type: ignore[attr-defined]
    assert "example.test/acme/engine" in result.stderr  # type: ignore[attr-defined]


def test_network_calls_abort_on_a_stall_under_a_day_long_cap(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Criterion 9 (Checkpoint 1 amendment 5): below 1 KB/s for 5 minutes
    # aborts the transfer; the subprocess cap is 24 hours, not 1 hour.
    from sources_shapes import add_upstream, new_archive, sync

    from llm_preserver.sources import git as git_module

    calls: list[tuple[list[str], float]] = []
    real = git_module._run

    def spy(argv: list[str], timeout: float, env: dict[str, str]) -> object:
        calls.append((list(argv), timeout))
        return real(argv, timeout, env)

    monkeypatch.setattr(git_module, "_run", spy)
    archive = new_archive(tmp_path)
    upstream = make_upstream(tmp_path)

    add_upstream(archive, upstream.url)
    upstream.commit()
    sync(archive, plan=True)
    sync(archive)

    stall = ["-c", "http.lowSpeedLimit=1000", "-c", "http.lowSpeedTime=300"]
    network = [(argv, t) for argv, t in calls if {"fetch", "ls-remote"} & set(argv)]
    assert {"fetch", "ls-remote"} <= {word for argv, _ in network for word in argv}
    for argv, timeout in network:
        assert timeout == 24 * 3600, argv
        joined = " ".join(argv)
        assert " ".join(stall) in joined, argv
    local = [(argv, t) for argv, t in calls if (argv, t) not in network]
    assert local
    assert all("http.lowSpeedLimit=1000" not in argv for argv, _ in local)
