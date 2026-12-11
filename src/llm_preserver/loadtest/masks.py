"""Host daemon sockets hidden inside the ``pair test`` sandbox (spec 0035 criterion 5).

A script that asks a host daemon to run work (``docker run``,
``podman``, ``systemd-run`` over D-Bus, ``lxc``/``incus exec``,
``virsh``, a command sent to a running tmux or screen server) would run
that work outside the sandbox, with the network. Each such socket that
exists is masked: a socket file by bind-mounting ``/dev/null`` over it,
a directory by an empty tmpfs. The directories are the tmux and screen
socket directories and the docker client configuration directory
(``$DOCKER_CONFIG``, else ``$HOME/.docker``), whose contexts can point
the client at another daemon. ``/run`` as a whole stays visible, so the
NVIDIA driver's helpers keep working. Any other daemon a script can
reach is not masked.

:func:`socket_masks` is pure: the environment, the user id, and the
``exists``/``realpath`` checks are passed in, so it is tested on any OS.
"""

import os
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Literal
from urllib.parse import unquote

MaskKind = Literal["socket", "dir"]
"""``socket``: ``--ro-bind /dev/null PATH``; ``dir``: ``--tmpfs PATH``."""

SYSTEM_SOCKETS = (
    "/run/docker.sock",
    "/var/run/docker.sock",
    "/run/containerd/containerd.sock",
    "/run/podman/podman.sock",
    "/run/systemd/private",
    "/run/dbus/system_bus_socket",
    "/var/snap/lxd/common/lxd/unix.socket",
    "/var/lib/lxd/unix.socket",
    "/var/lib/incus/unix.socket",
    "/run/libvirt/libvirt-sock",
    "/run/libvirt/libvirt-sock-ro",
)
"""Daemon sockets at fixed paths."""

RUNTIME_SOCKETS = (
    "docker.sock",
    "podman/podman.sock",
    "bus",
    "systemd/private",
    "libvirt/libvirt-sock",
)
"""Per-user daemon sockets under ``$XDG_RUNTIME_DIR``."""

SOCKET_VARIABLES = (
    "DOCKER_HOST",
    "CONTAINER_HOST",
    "DBUS_SESSION_BUS_ADDRESS",
    "DBUS_SYSTEM_BUS_ADDRESS",
)
"""Environment variables that may name a ``unix:`` socket."""


@dataclass(frozen=True)
class Mask:
    """One path hidden inside the sandbox.

    Attributes:
        path: The path, as its realpath.
        kind: ``socket`` (a file masked by ``/dev/null``) or ``dir``
            (a directory masked by an empty tmpfs).
    """

    path: str
    kind: MaskKind


def socket_masks(
    env: Mapping[str, str],
    uid: int,
    exists: Callable[[str], bool],
    *,
    realpath: Callable[[str], str] = os.path.realpath,
) -> list[Mask]:
    """The daemon sockets and session directories to mask, those that exist.

    Args:
        env: The environment the script will inherit.
        uid: The caller's user id (names the tmux directory and the
            default ``$XDG_RUNTIME_DIR``).
        exists: Whether a path exists on the host.
        realpath: Resolves symlinks (``/var/run`` is usually ``/run``).

    Returns:
        Each existing candidate once, by its realpath, in candidate order.
    """
    found: list[Mask] = []
    seen: set[str] = set()
    for path, kind in _candidates(env, uid):
        if not exists(path):
            continue
        real = realpath(path)
        if real in seen:
            continue
        seen.add(real)
        found.append(Mask(path=real, kind=kind))
    return found


def _candidates(env: Mapping[str, str], uid: int) -> list[tuple[str, MaskKind]]:
    runtime = env.get("XDG_RUNTIME_DIR") or f"/run/user/{uid}"
    sockets = [*SYSTEM_SOCKETS, *(f"{runtime}/{name}" for name in RUNTIME_SOCKETS)]
    for variable in SOCKET_VARIABLES:
        sockets += unix_socket_paths(env.get(variable, ""))
    tmux_socket = env.get("TMUX", "").split(",", 1)[0]  # "<socket>,<server pid>,<session>"
    if tmux_socket.startswith("/"):
        sockets.append(tmux_socket)
    tmux_base = env.get("TMUX_TMPDIR") or "/tmp"  # noqa: S108 - tmux's own default
    dirs = [f"{tmux_base}/tmux-{uid}", "/run/screen", "/var/run/screen"]
    dirs += [path for path in (env.get("SCREENDIR", ""), _docker_config(env)) if path[:1] == "/"]
    return [(path, "socket") for path in sockets] + [(path, "dir") for path in dirs]


def _docker_config(env: Mapping[str, str]) -> str:
    """The docker client configuration directory: ``$DOCKER_CONFIG``, else ``$HOME/.docker``."""
    if env.get("DOCKER_CONFIG"):
        return env["DOCKER_CONFIG"]
    home = env.get("HOME", "")
    return f"{home}/.docker" if home else ""


def unix_socket_paths(value: str) -> list[str]:
    """Filesystem socket paths named by a ``DOCKER_HOST``-style or D-Bus address.

    ``unix:///path`` (Docker, Podman) and ``unix:path=/path,...`` (D-Bus,
    ``;``-separated, percent-escaped) are read; abstract sockets and any
    other transport are skipped (the new network namespace hides them).
    """
    paths: list[str] = []
    for address in value.split(";"):
        address = address.strip()
        if address.startswith("unix://"):
            path = address.removeprefix("unix://")
            if path.startswith("/"):
                paths.append(path)
        elif address.startswith("unix:"):
            for part in address.removeprefix("unix:").split(","):
                key, _, raw = part.partition("=")
                if key == "path" and raw.startswith("/"):
                    paths.append(unquote(raw))
    return paths
