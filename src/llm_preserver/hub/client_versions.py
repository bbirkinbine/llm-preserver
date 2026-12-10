"""The installed Hugging Face client stack, read from distribution metadata.

Spec 0030 (issue #85): every pull logs, and every newly fetched file
records, the ``huggingface-hub`` and ``hf-xet`` versions it ran with, so
a later fixity question ("which files came through the client that
corrupted shards?") has an answer.

Versions come from installed distribution metadata, never from
importing ``hf_xet``: the ``--hf-logging`` flag (spec 0008) depends on
``hf_xet`` being imported lazily inside the download path, after the
flag has set ``RUST_LOG``.

External-reference provenance: ``huggingface_hub`` v1.26.0 (support
floor) and v1.33.0 (lock), Apache-2.0, retrieved 2026-12-10 from
https://raw.githubusercontent.com/huggingface/huggingface_hub/v1.26.0/src/huggingface_hub/utils/_runtime.py
https://raw.githubusercontent.com/huggingface/huggingface_hub/v1.33.0/src/huggingface_hub/utils/_runtime.py
At both tags ``is_xet_available()`` is exactly "``HF_HUB_DISABLE_XET``
is false and ``importlib.metadata`` finds an ``hf_xet`` distribution";
the client itself never imports ``hf_xet`` to decide. Mirroring that
here (rather than calling the private function) is what lets
``requested_transport`` know for certain when Xet is off.
"""

from dataclasses import dataclass
from importlib.metadata import PackageNotFoundError, version

from huggingface_hub import constants

from llm_preserver.hub.types import RequestedTransport


@dataclass(frozen=True)
class InstalledClients:
    """The Hugging Face client versions installed in this environment.

    Attributes:
        huggingface_hub: The ``huggingface-hub`` distribution version.
        hf_xet: The ``hf-xet`` distribution version; None when it is not
            installed (the client then cannot use Xet).
    """

    huggingface_hub: str
    hf_xet: str | None


def hf_xet_version() -> str | None:
    """The installed ``hf-xet`` version, or None when it is not installed."""
    try:
        return version("hf-xet")
    except PackageNotFoundError:
        return None


def huggingface_hub_version() -> str:
    """The installed ``huggingface-hub`` version (always installed here)."""
    return version("huggingface-hub")


def installed_clients() -> InstalledClients:
    """Both client versions, read once from distribution metadata.

    Returns:
        The installed ``huggingface-hub`` and ``hf-xet`` versions.
    """
    return InstalledClients(huggingface_hub=huggingface_hub_version(), hf_xet=hf_xet_version())


def requested_transport(*, capped: bool) -> RequestedTransport:
    """The transport an ordinary download asks the client for.

    ``http`` when the tool knows the client cannot take Xet: a cap
    forces plain HTTP (spec 0028), ``HF_HUB_DISABLE_XET`` is set (read at
    call time, as the client reads it), or no ``hf-xet`` distribution is
    installed. Otherwise ``client-default``: the client picks Xet or
    plain HTTP per file inside the call, and nothing public reveals
    which (spec 0030 criterion 8).

    Args:
        capped: Whether the client paces downloads to a ``--max-rate`` cap.

    Returns:
        The requested transport label.
    """
    if capped or constants.HF_HUB_DISABLE_XET or hf_xet_version() is None:
        return "http"
    return "client-default"
