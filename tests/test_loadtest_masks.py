"""More daemon sockets and session directories masked in the sandbox (spec 0035 criterion 5).

Beyond docker, containerd, podman, D-Bus and the systemd manager
(``test_loadtest_sandbox.py``): the LXD, Incus and libvirt sockets, the
tmux server socket named by ``TMUX`` (its first comma field), the docker
client configuration directory (``$DOCKER_CONFIG``, else
``$HOME/.docker``: it holds docker contexts, which can point the client
at another daemon), and the screen directory named by ``$SCREENDIR``.
Only paths that exist are masked, each once by its realpath.

Expected red: behavior ``AssertionError`` (an empty mask list) until
:mod:`llm_preserver.loadtest.masks` names them.
"""

import pytest

from llm_preserver.loadtest.masks import socket_masks

UID = 1000
XDG = f"/run/user/{UID}"
ENV = {"XDG_RUNTIME_DIR": XDG}


def masks_of(
    env: dict[str, str], present: set[str], aliases: dict[str, str] | None = None
) -> list[tuple[str, str]]:
    links = aliases or {}
    found = socket_masks(env, UID, lambda path: path in present, realpath=lambda p: links.get(p, p))
    return [(mask.path, mask.kind) for mask in found]


@pytest.mark.parametrize(
    "path",
    [
        "/var/snap/lxd/common/lxd/unix.socket",
        "/var/lib/lxd/unix.socket",
        "/var/lib/incus/unix.socket",
        "/run/libvirt/libvirt-sock",
        "/run/libvirt/libvirt-sock-ro",
        f"{XDG}/libvirt/libvirt-sock",
    ],
)
def test_lxd_incus_and_libvirt_sockets_that_exist_are_masked(path: str) -> None:
    assert masks_of(ENV, {path}) == [(path, "socket")]


def test_the_tmux_server_socket_named_by_tmux_is_masked() -> None:
    socket_path = "/home/me/tmux-sockets/work"
    env = {**ENV, "TMUX": f"{socket_path},4242,0"}

    assert masks_of(env, {socket_path}) == [(socket_path, "socket")]


@pytest.mark.parametrize("value", ["", ",4242,0", "relative/sock,1,0", "default"])
def test_a_tmux_value_naming_no_absolute_socket_masks_nothing(value: str) -> None:
    present = {"relative/sock", "default", ""}

    assert masks_of({**ENV, "TMUX": value}, present) == []


@pytest.mark.parametrize(
    ("env", "directory"),
    [
        ({"HOME": "/home/me"}, "/home/me/.docker"),
        ({"HOME": "/home/me", "DOCKER_CONFIG": "/srv/docker-cfg"}, "/srv/docker-cfg"),
        ({"SCREENDIR": "/home/me/.screen"}, "/home/me/.screen"),
    ],
    ids=["docker-config-default", "docker-config-variable", "screendir"],
)
def test_the_docker_client_config_and_screendir_directories_are_masked_whole(
    env: dict[str, str], directory: str
) -> None:
    assert masks_of({**ENV, **env}, {directory}) == [(directory, "dir")]


def test_docker_config_wins_over_the_home_default() -> None:
    env = {**ENV, "HOME": "/home/me", "DOCKER_CONFIG": "/srv/docker-cfg"}

    assert masks_of(env, {"/home/me/.docker"}) == []


def test_the_tmux_tmpdir_directory_is_masked_whole() -> None:
    directory = f"/home/me/tmux-tmp/tmux-{UID}"

    assert masks_of({**ENV, "TMUX_TMPDIR": "/home/me/tmux-tmp"}, {directory}) == [
        (directory, "dir")
    ]


def test_new_masks_are_skipped_when_absent_and_deduplicated_by_realpath() -> None:
    env = {
        **ENV,
        "HOME": "/home/me",
        "SCREENDIR": "/home/me/.screen-link",
        "TMUX": "/home/me/tmux-link,1,0",
    }
    present = {"/home/me/.screen-link", "/run/screen", "/home/me/tmux-link", "/var/lib/lxd/x"}
    aliases = {"/home/me/.screen-link": "/run/screen", "/home/me/tmux-link": "/run/docker.sock"}

    found = masks_of(env, present | {"/run/docker.sock"}, aliases)

    assert sorted(found) == [("/run/docker.sock", "socket"), ("/run/screen", "dir")]


@pytest.mark.parametrize(
    "env",
    [{"SCREENDIR": "screen-dir"}, {"DOCKER_CONFIG": "docker-cfg"}, {"HOME": "me"}],
    ids=["screendir", "docker-config", "home"],
)
def test_a_relative_directory_from_the_environment_is_not_masked(env: dict[str, str]) -> None:
    assert masks_of({**ENV, **env}, {"screen-dir", "docker-cfg", "me/.docker"}) == []
