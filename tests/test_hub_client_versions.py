"""Client versions and the requested transport at the hub seam (spec 0030, pass 2).

Criterion 5: versions come from installed distribution metadata, never
from importing ``hf_xet`` (the spec 0008 lazy-import tripwire).
Criterion 8 and checkpoint answer 1: the transport the tool *requests*
is ``http`` only when it knows Xet is off (a cap, the user's
``HF_HUB_DISABLE_XET``, or no ``hf-xet`` distribution installed), and
otherwise the neutral ``client-default``, because nothing public
reveals which path the client then takes.

``HF_HUB_DISABLE_XET`` is parsed from the environment at import, so
these tests set the module constant, not the variable. The module under
test is imported inside each test body, so a missing module fails each
test on its own rather than breaking collection.
"""

import dataclasses
import importlib.metadata
import shlex
import subprocess
import sys
import typing
from pathlib import Path
from types import ModuleType

import pytest
import yaml
from huggingface_hub import constants as hf_constants

import llm_preserver.hub as hub
from llm_preserver.hub.types import HubClientProtocol
from llm_preserver.rate import MaxRate

_real_version = importlib.metadata.version


def _client_versions() -> ModuleType:
    from llm_preserver.hub import client_versions

    return client_versions


def _without_hf_xet_distribution(monkeypatch: pytest.MonkeyPatch, module: ModuleType) -> None:
    """Make distribution metadata answer "not installed" for hf-xet only.

    Patched both on ``importlib.metadata`` and on the module (for a
    ``from importlib.metadata import version`` import), so either
    import style reads the fake.
    """

    def fake_version(name: str) -> str:
        if name.replace("_", "-").lower() == "hf-xet":
            raise importlib.metadata.PackageNotFoundError(name)
        return _real_version(name)

    monkeypatch.setattr(importlib.metadata, "version", fake_version)
    monkeypatch.setattr(module, "version", fake_version, raising=False)


# --- installed client versions ----------------------------------------------


def test_hf_xet_version_reads_the_installed_distribution() -> None:
    assert _client_versions().hf_xet_version() == _real_version("hf-xet")


def test_huggingface_hub_version_reads_the_installed_distribution() -> None:
    assert _client_versions().huggingface_hub_version() == _real_version("huggingface-hub")


def test_hf_xet_version_is_none_when_the_distribution_is_not_installed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Criterion 5: an absent hf-xet reads as ``not installed``, never as a crash."""
    module = _client_versions()
    _without_hf_xet_distribution(monkeypatch, module)

    assert module.hf_xet_version() is None


def test_installed_clients_carries_both_versions_from_metadata() -> None:
    module = _client_versions()

    clients = module.installed_clients()

    assert isinstance(clients, module.InstalledClients)
    assert clients.huggingface_hub == _real_version("huggingface-hub")
    assert clients.hf_xet == _real_version("hf-xet")


def test_installed_clients_has_no_hf_xet_version_when_it_is_not_installed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    module = _client_versions()
    _without_hf_xet_distribution(monkeypatch, module)

    clients = module.installed_clients()

    assert clients.hf_xet is None
    assert clients.huggingface_hub == _real_version("huggingface-hub")


def test_installed_clients_is_a_frozen_dataclass_of_exactly_two_fields() -> None:
    """The record copies these values; a mutable carrier could drift after the write."""
    module = _client_versions()
    clients = module.installed_clients()

    assert [f.name for f in dataclasses.fields(module.InstalledClients)] == [
        "huggingface_hub",
        "hf_xet",
    ]
    with pytest.raises(dataclasses.FrozenInstanceError):
        clients.hf_xet = "0.0.0"  # type: ignore[misc]


def test_reading_versions_and_transport_never_imports_hf_xet() -> None:
    """Spec 0008 tripwire: hf_xet reads RUST_LOG on import, so it must stay lazy.

    Importing ``llm_preserver.hub`` and building a ``HubClient`` leave
    ``hf_xet`` unimported today (checked in a fresh process before this
    test was written), so this can only fail on the new reads.
    """
    code = (
        "import sys\n"
        "from llm_preserver.hub import HubClient, client_versions\n"
        "client_versions.installed_clients()\n"
        "HubClient().requested_transport()\n"
        "sys.exit(3 if 'hf_xet' in sys.modules else 0)\n"
    )
    # S603: argv is sys.executable plus a hard-coded literal — nothing untrusted.
    proc = subprocess.run(  # noqa: S603
        [sys.executable, "-c", code], check=False, capture_output=True, text=True
    )

    assert proc.returncode != 3, "reading client versions or the transport imported hf_xet"
    assert proc.returncode == 0, proc.stderr


# --- requested transport ----------------------------------------------------


def _xet_installed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(_client_versions(), "hf_xet_version", lambda: "1.8.2")


def test_requested_transport_is_client_default_when_nothing_turns_xet_off(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Never ``xet``: the client picks Xet from a HEAD the tool never sees (criterion 8)."""
    monkeypatch.setattr(hf_constants, "HF_HUB_DISABLE_XET", False)
    _xet_installed(monkeypatch)

    assert hub.HubClient().requested_transport() == "client-default"


def test_requested_transport_is_http_for_a_capped_client(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A capped download forces plain HTTP (spec 0028), so the tool knows the transport."""
    monkeypatch.setattr(hf_constants, "HF_HUB_DISABLE_XET", False)
    _xet_installed(monkeypatch)
    capped = hub.HubClient(max_rate=MaxRate(bytes_per_second=100 * 1024, text="100K"))

    assert capped.requested_transport() == "http"


def test_requested_transport_reads_the_users_xet_switch_at_call_time(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Built with Xet on, asked after the switch flips: the answer follows the switch."""
    monkeypatch.setattr(hf_constants, "HF_HUB_DISABLE_XET", False)
    _xet_installed(monkeypatch)
    client = hub.HubClient()

    monkeypatch.setattr(hf_constants, "HF_HUB_DISABLE_XET", True)

    assert client.requested_transport() == "http"


def test_requested_transport_is_http_when_hf_xet_is_not_installed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Checkpoint answer 1: no hf-xet distribution means the client can only use HTTP."""
    monkeypatch.setattr(hf_constants, "HF_HUB_DISABLE_XET", False)
    monkeypatch.setattr(_client_versions(), "hf_xet_version", lambda: None)

    assert hub.HubClient().requested_transport() == "http"


def test_requested_transport_alias_names_exactly_the_two_labels() -> None:
    from llm_preserver.hub.types import RequestedTransport

    assert hub.RequestedTransport is RequestedTransport
    value = getattr(RequestedTransport, "__value__", RequestedTransport)
    assert set(typing.get_args(value)) == {"client-default", "http"}


@pytest.mark.parametrize("method", ["requested_transport", "download_plain_http"])
def test_hub_protocol_declares_the_spec_0030_methods(method: str) -> None:
    assert callable(getattr(HubClientProtocol, method, None))


def _offline_contract_arguments() -> list[str]:
    """The pytest arguments of the workflow's offline-contracts step.

    Parsed as the shell sees them: ``\\``-continued lines are joined into
    one logical command first. A file named on a line the continuation
    does not reach is a separate shell command, not a pytest argument,
    and must not count (a substring check passed with exactly that bug).
    """
    workflow = yaml.safe_load(
        (
            Path(__file__).resolve().parents[1]
            / ".github"
            / "workflows"
            / "hf-client-compatibility.yml"
        ).read_text(encoding="utf-8")
    )
    steps = workflow["jobs"]["compatibility"]["steps"]
    (run,) = [s["run"] for s in steps if s.get("name") == "Run offline adapter contracts"]
    logical = run.replace("\\\n", " ").splitlines()
    (command,) = [line for line in logical if line.strip().startswith("uv run --no-sync pytest")]
    return shlex.split(command)


def test_retry_and_version_contracts_run_in_the_client_compatibility_matrix() -> None:
    """The floor and the lock must both run these, or a moved client internal fails nobody."""
    arguments = _offline_contract_arguments()

    for name in (
        "tests/test_hf_client_http_retry_contract.py",
        "tests/test_hub_client_versions.py",
    ):
        assert name in arguments
