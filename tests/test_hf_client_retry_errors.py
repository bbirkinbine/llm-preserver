"""Spec 0030 review round: the retry seam's failure modes, on the real client.

- A network failure on the retry's HEAD request: with
  ``force_download=True`` the client wraps it in a bare ``ValueError``
  ("Force download failed due to the above error."), at the floor and
  the lock alike. It must map to the same fault domain as on a first
  attempt (exit 3), not escape as a traceback, and must not be mistaken
  for the plain-HTTP size refusal.
- The exit-2 message for an uncapped file over the plain-HTTP limit
  names the cause the tool can establish, and claims nothing else:
  ``HF_HUB_DISABLE_XET`` set, ``hf-xet`` not installed, or neither (the
  hub served the file without Xet metadata).
"""

from pathlib import Path
from typing import Any

import httpx
import pytest
from hf_offline_shapes import COMMIT, FILENAME, REPO_ID, install_offline_hub
from huggingface_hub import constants as hf_constants
from huggingface_hub.utils import _http as hf_http
from test_hf_client_rate_xet_contract import BODY, _XetEndpoint

import llm_preserver.hub as hub
from llm_preserver.hub import client as hub_client
from llm_preserver.hub import client_versions

_TOO_LARGE = (
    "The file is too large to be downloaded using the regular download method. "
    "Use `hf_xet` instead."
)


class _LinkDrops:
    """Serves normally until ``down`` is set, then refuses every connection."""

    def __init__(self) -> None:
        self.inner = _XetEndpoint(BODY)
        self.down = False

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if self.down:
            raise httpx.ConnectError("connection refused (test)", request=request)
        return self.inner(request)


def test_a_dropped_link_on_the_retry_maps_like_a_dropped_link_on_the_first_try(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pytest.importorskip("hf_xet")
    # The client backs off between connection retries (1s, 2s, 4s, ...);
    # skip the waits, keep the retries.
    monkeypatch.setattr(hf_http.time, "sleep", lambda _seconds: None)
    endpoint = _LinkDrops()
    with install_offline_hub(tmp_path, monkeypatch, endpoint):
        monkeypatch.setattr(hf_constants, "HF_HUB_DISABLE_XET", False)
        endpoint.down = True
        client = hub.HubClient()
        with pytest.raises(hub.PullError) as first:
            client.download(REPO_ID, FILENAME, COMMIT, tmp_path / "a")

        with pytest.raises(hub.PullError) as retry:
            client.download_plain_http(REPO_ID, FILENAME, COMMIT, tmp_path / "b")

    assert type(retry.value) is type(first.value)
    assert isinstance(retry.value, hub.PullEnvError)
    # Not the size refusal: a dropped link must not read as "over the limit".
    assert not isinstance(retry.value, hub.PullHttpLimitError)
    assert hf_constants.HF_HUB_DISABLE_XET is False


def _refuse_as_too_large(**_: Any) -> str:
    raise ValueError(_TOO_LARGE)


def _uncapped_refusal(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> str:
    monkeypatch.setattr(hub_client, "hf_hub_download", _refuse_as_too_large)
    with pytest.raises(hub.PullUserError) as caught:
        hub.HubClient().download(REPO_ID, FILENAME, COMMIT, tmp_path / "staging")
    assert not isinstance(caught.value, hub.PullHttpLimitError)
    return str(caught.value)


def test_the_refusal_with_hf_xet_installed_and_the_switch_unset_blames_neither(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A file the hub serves without Xet metadata takes plain HTTP anyway."""
    monkeypatch.setattr(hf_constants, "HF_HUB_DISABLE_XET", False)
    monkeypatch.setattr(client_versions, "hf_xet_version", lambda: "1.8.2")

    message = _uncapped_refusal(monkeypatch, tmp_path)

    assert "not installed" not in message
    assert "HF_HUB_DISABLE_XET is set" not in message
    assert "without Xet metadata" in message


def test_the_refusal_without_hf_xet_says_it_is_not_installed(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(hf_constants, "HF_HUB_DISABLE_XET", False)
    monkeypatch.setattr(client_versions, "hf_xet_version", lambda: None)

    message = _uncapped_refusal(monkeypatch, tmp_path)

    assert "hf-xet is not installed" in message


def test_the_refusal_with_the_switch_set_names_the_switch(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(hf_constants, "HF_HUB_DISABLE_XET", True)
    monkeypatch.setattr(client_versions, "hf_xet_version", lambda: "1.8.2")

    message = _uncapped_refusal(monkeypatch, tmp_path)

    assert "HF_HUB_DISABLE_XET is set" in message
    assert "not installed" not in message
