"""The sandbox probe: proof the network is denied before any script runs (spec 0035 4, 5).

:data:`PROBE_CODE` runs as ``[python, "-I", "-c", PROBE_CODE, *socket_paths]``
inside the same sandbox the script will use. It prints one JSON object,
``{"interfaces": [names], "reachable": [paths]}``: every network
interface it sees (``socket.if_nameindex``, not ``/sys/class/net``,
which shows the host's) and every masked socket path that still accepts
a ``connect()``. :func:`judge_probe` turns that into problems; any
problem refuses the run at exit 3.
"""

import json
from typing import TypeGuard

PROBE_CODE = """
import json, socket, sys
reachable = []
for path in sys.argv[1:]:
    probe = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    probe.settimeout(5)
    try:
        probe.connect(path)
    except OSError:
        pass
    else:
        reachable.append(path)
    finally:
        probe.close()
names = [name for _, name in socket.if_nameindex()]
print(json.dumps({"interfaces": names, "reachable": reachable}))
"""
"""The probe program; socket paths to try follow it as arguments."""

LOOPBACK = "lo"


def judge_probe(stdout: str) -> list[str]:
    """The probe's problems: one per non-loopback interface and per reachable socket.

    Args:
        stdout: What the probe printed.

    Returns:
        Problems, each naming the interface or path; empty when the
        sandbox sees only ``lo`` and no socket answers. Output that is
        not the probe's report is one problem (the sandbox may not have
        started).
    """
    report = _parse(stdout)
    if report is None:
        return ["the sandbox probe printed no readable report; the sandbox may not have started"]
    interfaces, reachable = report
    problems = [
        f"the sandbox sees network interface {name}; only {LOOPBACK} may be present"
        for name in interfaces
        if name != LOOPBACK
    ]
    problems += [
        f"{path} accepts connections inside the sandbox; a host daemon could run work outside it"
        for path in reachable
    ]
    return problems


def _parse(stdout: str) -> tuple[list[str], list[str]] | None:
    try:
        loaded: object = json.loads(stdout)
    except ValueError:
        return None
    if not isinstance(loaded, dict):
        return None
    interfaces, reachable = loaded.get("interfaces"), loaded.get("reachable")
    if not _strings(interfaces) or not _strings(reachable):
        return None
    return list(interfaces), list(reachable)


def _strings(value: object) -> TypeGuard[list[str]]:
    return isinstance(value, list) and all(isinstance(item, str) for item in value)
