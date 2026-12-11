"""The ``pair test`` sandbox on any OS (spec 0035 criteria 4, 5): ``bwrap``
argv, daemon-socket masks, the probe's judge, and ``open_sandbox``'s
refusals with ``which``/``run`` faked. Live: ``test_loadtest_bwrap_live.py``.

Planned API (choices the plan leaves open, fixed here):

* ``llm_preserver.loadtest.masks``: ``Mask(path: str, kind)`` with
  ``kind`` ``"socket"`` (masked by ``--ro-bind /dev/null PATH``) or
  ``"dir"`` (masked by ``--tmpfs PATH``: the tmux and screen socket
  directories). ``socket_masks(env, uid, exists, *, realpath=os.path.
  realpath) -> list[Mask]`` keeps only paths ``exists`` accepts, and
  reports each by its realpath, once.
* ``llm_preserver.loadtest.sandbox``: ``bwrap_argv(command, *, cwd,
  archive, masks, bwrap) -> list[str]``, the command after a ``--``;
  ``open_sandbox(archive, *, system=sys.platform, which=shutil.which,
  run=subprocess.run) -> Sandbox``. ``run`` is called like
  ``subprocess.run(argv, capture_output=True, text=True, ...)`` for
  ``[bwrap, "--version"]`` and for the probe, and returns an object with
  ``returncode``, ``stdout`` and ``stderr`` as ``str``. Every refusal
  raises ``SourceEnvError`` (exit 3).
* ``llm_preserver.loadtest.probe``: ``PROBE_CODE`` runs as ``[python,
  "-I", "-c", PROBE_CODE, *socket_paths]`` and prints one JSON object,
  ``{"interfaces": [names], "reachable": [paths]}``; ``judge_probe(stdout)
  -> list[str]`` returns one problem per non-``lo`` interface and per
  reachable path (naming it), or one problem for unparseable output.

Expected red: ``ModuleNotFoundError`` for ``llm_preserver.loadtest``.
"""

import json
import os
import socket
import subprocess
import sys
import tempfile
from collections.abc import Sequence
from pathlib import Path

import pytest

from llm_preserver.loadtest.masks import Mask, socket_masks
from llm_preserver.loadtest.probe import PROBE_CODE, judge_probe
from llm_preserver.loadtest.sandbox import bwrap_argv, open_sandbox
from llm_preserver.sources.errors import SourceEnvError

UID = 1000
XDG = f"/run/user/{UID}"
ENV = {"XDG_RUNTIME_DIR": XDG}
BWRAP = "/usr/bin/bwrap"
COMMAND = ["bash", "/tmp/private/load-test.sh"]  # noqa: S108 - a string, nothing is created
CWD = "/tmp/fresh-cwd"  # noqa: S108
ARCHIVE = "/srv/models-archive"


def find(argv: Sequence[str], part: Sequence[str]) -> int:
    """Index of the first contiguous ``part`` in ``argv``, or -1."""
    width = len(part)
    for start in range(len(argv) - width + 1):
        if list(argv[start : start + width]) == list(part):
            return start
    return -1


def masks_of(env: dict[str, str], present: set[str], aliases: dict[str, str] | None = None):
    links = aliases or {}
    found = socket_masks(env, UID, lambda path: path in present, realpath=lambda p: links.get(p, p))
    return [(mask.path, mask.kind) for mask in found]


def argv_with(masks: list[Mask]) -> list[str]:
    return bwrap_argv(COMMAND, cwd=CWD, archive=ARCHIVE, masks=masks, bwrap=BWRAP)


def test_bwrap_argv_denies_the_network_in_a_new_pid_namespace_and_session() -> None:
    argv = argv_with([])

    assert argv[0] == BWRAP
    for flag in ("--unshare-net", "--unshare-pid", "--new-session", "--die-with-parent"):
        assert flag in argv, flag
    assert "--share-net" not in argv
    assert find(argv, ["--proc", "/proc"]) > find(argv, ["--dev-bind", "/", "/"]) >= 0
    assert find(argv, ["--chdir", CWD]) >= 0
    assert argv[-len(COMMAND) - 1 :] == ["--", *COMMAND]


def test_bwrap_argv_binds_the_host_first_then_the_archive_read_only_then_masks() -> None:
    sock, tmux = "/run/docker.sock", f"/tmp/tmux-{UID}"  # noqa: S108
    argv = argv_with([Mask(path=sock, kind="socket"), Mask(path=tmux, kind="dir")])

    host = find(argv, ["--dev-bind", "/", "/"])
    archive = find(argv, ["--ro-bind", ARCHIVE, ARCHIVE])
    socket_mask = find(argv, ["--ro-bind", "/dev/null", sock])
    dir_mask = find(argv, ["--tmpfs", tmux])
    assert 0 <= host < archive < min(socket_mask, dir_mask), argv
    mounts = {"--bind", "--ro-bind", "--dev-bind", "--tmpfs", "--proc", "--dev"}
    assert not mounts & set(argv[1:host]), "the host bind must be the first mount"
    assert max(socket_mask, dir_mask) < argv.index("--")


DAEMON_SOCKETS = [
    "/run/docker.sock",
    "/var/run/docker.sock",
    "/run/containerd/containerd.sock",
    "/run/podman/podman.sock",
    f"{XDG}/docker.sock",
    f"{XDG}/podman/podman.sock",
    f"{XDG}/bus",
    f"{XDG}/systemd/private",
    "/run/systemd/private",
    "/run/dbus/system_bus_socket",
]
SESSION_DIRS = [f"/tmp/tmux-{UID}", "/run/screen"]  # noqa: S108


@pytest.mark.parametrize("path", DAEMON_SOCKETS)
def test_each_daemon_socket_that_exists_is_masked(path: str) -> None:
    assert masks_of(ENV, {path}) == [(path, "socket")]


@pytest.mark.parametrize("path", SESSION_DIRS)
def test_tmux_and_screen_socket_directories_are_masked_whole(path: str) -> None:
    assert masks_of(ENV, {path}) == [(path, "dir")]


@pytest.mark.parametrize(
    ("variable", "value", "path"),
    [
        (
            "DOCKER_HOST",
            "unix:///home/me/.docker/run/docker.sock",
            "/home/me/.docker/run/docker.sock",
        ),
        ("CONTAINER_HOST", "unix:///home/me/podman/alt.sock", "/home/me/podman/alt.sock"),
        (
            "DBUS_SESSION_BUS_ADDRESS",
            "unix:path=/home/me/dbus-session,guid=0a1b",
            "/home/me/dbus-session",
        ),
        (
            "DBUS_SYSTEM_BUS_ADDRESS",
            "unix:path=/var/lib/dbus/alt_socket",
            "/var/lib/dbus/alt_socket",
        ),
    ],
)
def test_a_unix_socket_named_by_the_environment_is_masked(
    variable: str, value: str, path: str
) -> None:
    assert masks_of({**ENV, variable: value}, {path}) == [(path, "socket")]


def test_masks_are_deduplicated_by_realpath() -> None:
    env = {**ENV, "DOCKER_HOST": "unix:///var/run/docker.sock"}
    present = {"/run/docker.sock", "/var/run/docker.sock", "/run/screen", "/var/run/screen"}
    aliases = {"/var/run/docker.sock": "/run/docker.sock", "/var/run/screen": "/run/screen"}

    found = masks_of(env, present, aliases)

    assert sorted(found) == [("/run/docker.sock", "socket"), ("/run/screen", "dir")]


def test_paths_that_do_not_exist_are_not_masked() -> None:
    env = {
        **ENV,
        "DOCKER_HOST": "unix:///home/me/docker.sock",
        "DBUS_SESSION_BUS_ADDRESS": "unix:path=/home/me/bus",
    }

    assert masks_of(env, set()) == []


def probe_output(interfaces: list[str], reachable: list[str]) -> str:
    return json.dumps({"interfaces": interfaces, "reachable": reachable}) + "\n"


def test_a_probe_that_sees_only_loopback_and_no_socket_passes() -> None:
    assert judge_probe(probe_output(["lo"], [])) == []


def test_the_real_probe_reports_host_interfaces_and_a_reachable_socket() -> None:
    """Run ``PROBE_CODE`` unsandboxed: the host has interfaces and a live socket."""
    short = Path(tempfile.mkdtemp(prefix="lp-", dir="/tmp"))  # short: AF_UNIX path limit
    path = str(short / "d.sock")
    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        server.bind(path)
        server.listen(1)
        done = subprocess.run(  # noqa: S603 - argv list
            [sys.executable, "-I", "-c", PROBE_CODE, path],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
    finally:
        server.close()
        Path(path).unlink(missing_ok=True)
        short.rmdir()

    problems = judge_probe(done.stdout)
    host = [name for _, name in socket.if_nameindex() if name != "lo"]
    assert any(path in problem for problem in problems), problems
    assert any(name in problem for problem in problems for name in host), problems


class FakeRun:
    """Stands in for ``subprocess.run``: ``--version`` and the probe.

    Like bwrap, the probe sends ``exit-code`` only when it ran (``probe_code`` 0).
    """

    def __init__(self, probe: str, *, probe_code: int = 0, probe_err: str = "") -> None:
        self.probe, self.probe_code, self.probe_err = probe, probe_code, probe_err
        self.calls: list[list[str]] = []

    def __call__(self, argv: Sequence[str], **_: object) -> subprocess.CompletedProcess[str]:
        argv = list(argv)
        self.calls.append(argv)
        if argv[1:] == ["--version"]:
            return subprocess.CompletedProcess(argv, 0, "bubblewrap 0.11.1\n", "")
        if self.probe_code == 0:
            os.write(int(argv[argv.index("--json-status-fd") + 1]), b'{"exit-code": 0}\n')
        return subprocess.CompletedProcess(argv, self.probe_code, self.probe, self.probe_err)


def which_bwrap(name: str) -> str | None:
    return BWRAP if name == "bwrap" else None


def open_with(run: FakeRun, **overrides: object):
    kwargs: dict[str, object] = {"system": "linux", "which": which_bwrap, "run": run}
    kwargs.update(overrides)
    return open_sandbox(Path(ARCHIVE), **kwargs)  # type: ignore[arg-type]


def test_open_sandbox_reports_the_bwrap_version_and_wraps_the_archive_read_only() -> None:
    run = FakeRun(probe_output(["lo"], []))

    sandbox = open_with(run)

    assert dict(sandbox.isolation) == {"mechanism": "bwrap", "version": "0.11.1"}
    probes = [argv for argv in run.calls if "-c" in argv]
    assert len(probes) == 1, "the probe runs once, before any script"
    assert probes[0][0] == BWRAP and "--unshare-net" in probes[0]
    assert PROBE_CODE in probes[0]
    wrapped = sandbox.wrap(COMMAND, Path(CWD))
    assert wrapped[0] == BWRAP
    assert find(wrapped, ["--ro-bind", ARCHIVE, ARCHIVE]) > 0
    assert wrapped[-len(COMMAND) :] == COMMAND


def test_open_sandbox_refuses_off_linux_without_running_anything() -> None:
    run = FakeRun(probe_output(["lo"], []))

    with pytest.raises(SourceEnvError) as info:
        open_with(run, system="darwin")

    assert info.value.exit_code == 3
    assert "darwin" in str(info.value)
    assert run.calls == []


def test_open_sandbox_refuses_when_bwrap_is_missing() -> None:
    run = FakeRun(probe_output(["lo"], []))

    with pytest.raises(SourceEnvError) as info:
        open_with(run, which=lambda name: None)

    assert info.value.exit_code == 3
    assert "bwrap" in str(info.value)
    assert run.calls == []


@pytest.mark.parametrize(
    ("stdout", "named"),
    [
        (probe_output(["lo", "eth0"], []), "eth0"),
        (probe_output(["lo"], ["/run/docker.sock"]), "/run/docker.sock"),
        ("Traceback (most recent call last):\n", None),
    ],
    ids=["interface", "reachable-socket", "garbage"],
)
def test_open_sandbox_refuses_when_the_probe_does_not_pass(stdout: str, named: str | None) -> None:
    with pytest.raises(SourceEnvError) as info:
        open_with(FakeRun(stdout))

    assert info.value.exit_code == 3
    if named is not None:
        assert named in str(info.value)


def test_open_sandbox_names_the_cause_when_the_sandbox_fails_to_start() -> None:
    cause = "bwrap: setting up uid map: Permission denied"
    run = FakeRun("", probe_code=1, probe_err=cause + "\n")

    with pytest.raises(SourceEnvError) as info:
        open_with(run)

    assert info.value.exit_code == 3
    assert "setting up uid map: Permission denied" in str(info.value)
