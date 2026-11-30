"""The one real-time test of the download cap (spec 0028, criteria 1 and 6).

Every other cap test injects a clock and a sleep. This one does not: it
serves a body from a real local socket, reads it with the installed
client's own ``http_get``, and paces it with a real ``TokenBucket`` on
``time.monotonic`` and ``time.sleep``, then measures. The pause sits in
``update_transfer`` inside ``http_get``'s read loop, so a slower read is
what the server sees; that claim is only testable against a socket.

The client's session is swapped for a bare ``httpx.Client`` with
``trust_env=False``: no proxy may intercept 127.0.0.1, and the client's
offline-mode request hook (``HF_HUB_OFFLINE``) must not refuse a request
that never leaves the machine. The body and the 1 MiB/s cap keep the
test near 2.5 s.
"""

import http.server
import threading
import time
from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest
from hf_offline_shapes import RecordingSink
from huggingface_hub import constants as hf_constants
from huggingface_hub import file_download, set_client_factory
from huggingface_hub.utils import _http as hf_http
from throttle_shapes import bar_class, make_throttle

RATE = 1024 * 1024
CHUNK = 64 * 1024
BODY = bytes(range(256)) * (10 * 1024)  # 2.5 MiB
TIMER_JITTER = 0.05
SLOW_RUNNER_SLACK = 1.5


class _BodyHandler(http.server.BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        self.send_response(200)
        self.send_header("Content-Length", str(len(BODY)))
        self.send_header("Content-Type", "application/octet-stream")
        self.end_headers()
        self.wfile.write(BODY)

    def log_message(self, format: str, *args: object) -> None:
        return None


@pytest.fixture
def local_url() -> Iterator[str]:
    """A real HTTP server on an ephemeral loopback port."""
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _BodyHandler)
    server.daemon_threads = True
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}/weights.bin"
    finally:
        server.shutdown()
        server.server_close()


@pytest.fixture
def bare_session() -> Iterator[None]:
    # Private read: restore whatever factory was installed, not an assumed default.
    previous = hf_http._GLOBAL_CLIENT_FACTORY
    set_client_factory(lambda: httpx.Client(trust_env=False, timeout=10))
    try:
        yield
    finally:
        set_client_factory(previous)


def test_capped_plain_http_read_averages_at_most_the_cap(
    local_url: str, bare_session: None, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Criterion 1 (one chunk of burst plus jitter) and criterion 6 (the meter sees the cap)."""
    from llm_preserver.token_bucket import TokenBucket

    monkeypatch.setattr(hf_constants, "DOWNLOAD_CHUNK_SIZE", CHUNK)
    sink = RecordingSink()
    bucket = TokenBucket(RATE, clock=time.monotonic, sleep=time.sleep)
    cls = bar_class(sink, make_throttle(bucket))
    target = tmp_path / "weights.bin"

    with target.open("wb") as out:
        start = time.monotonic()
        file_download.http_get(local_url, out, expected_size=len(BODY), tqdm_class=cls)
        elapsed = time.monotonic() - start

    assert target.read_bytes() == BODY
    assert sum(sink.calls) == len(BODY)
    assert elapsed >= (len(BODY) - CHUNK) / RATE - TIMER_JITTER
    assert elapsed <= len(BODY) / RATE + SLOW_RUNNER_SLACK
    # The meter's average: total / elapsed <= cap + one chunk / elapsed.
    assert sum(sink.calls) <= RATE * (elapsed + TIMER_JITTER) + CHUNK
