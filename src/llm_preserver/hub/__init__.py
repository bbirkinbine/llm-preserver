"""Hub access seam: the only package that imports ``huggingface_hub``.

Split from a single ``hub.py`` when spec 0006's discovery methods
crossed the 300-line cap: ``errors`` (fault domains + mapping),
``types`` (data types + the client protocol), ``client`` (the real
Hugging Face implementation). This ``__init__`` re-exports the
public API so every existing ``llm_preserver.hub`` import keeps
working.
"""

from . import client_versions
from .client import HubClient
from .errors import (
    PullDocRefreshError,
    PullEnvError,
    PullError,
    PullHttpLimitError,
    PullHubError,
    PullIntegrityError,
    PullInvalidIdError,
    PullReplaceableError,
    PullUserError,
    map_hub_exception,
)
from .types import HubClientProtocol, RepoFile, RepoInfo, RequestedTransport, TransferSink

__all__ = [
    "HubClient",
    "HubClientProtocol",
    "PullDocRefreshError",
    "PullEnvError",
    "PullError",
    "PullHttpLimitError",
    "PullHubError",
    "PullIntegrityError",
    "PullInvalidIdError",
    "PullReplaceableError",
    "PullUserError",
    "RepoFile",
    "RepoInfo",
    "RequestedTransport",
    "TransferSink",
    "client_versions",
    "map_hub_exception",
]
