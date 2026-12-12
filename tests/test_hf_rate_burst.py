"""What the network sees under the download cap (spec 0028, criterion 12 as amended).

``test_hf_rate_timing.py`` measures the reader's average, which a
bursty cap also satisfies: read a whole second of the cap at line rate,
then sleep for the rest of the second. The review round measured the
sender instead (a loopback server logging send times, the real
``http_get`` and bucket): at a 1 MiB/s cap with the first draft's
one-second reads, the sender ran at 11.7x the cap for about 200 ms and
then sat idle, because each pause reopens the TCP window by one whole
read. The read size is the burst size, so this test pins the amended
rule where it matters: on the server's side of the socket.

The server shrinks its send buffer (``SO_SNDBUF``) so a write returns
only once the bytes are on their way, and logs the time of every 16 KiB
block it writes. The client pins its receive buffer (``SO_RCVBUF``) as
well: Linux otherwise grows it toward ``tcp_rmem``'s maximum (32 MiB on
one host), so the server can hand most of the body to the client's
kernel without waiting on the reader, and the send log stops showing the
reader's pacing. Unpinned, the positive control below failed 8 of 20
runs on Linux (2026-12-12), both at its quarter-of-the-body guard and at
the burst bound; pinned at 64 KiB it passed 20 of 20, as did the main
test. The reader is the installed client's own ``http_get``
through the real capped bar class (``download_bar_class`` over
``make_throttle``) on ``time.monotonic`` and ``time.sleep``, with the
client read size set by ``chunk_size_for`` exactly as a capped
``HubClient`` does. The first 0.5 s is skipped: the kernel buffers on
both ends fill at line rate before the reader's pacing can show.

Rate and body were chosen by measurement (2026-11-29, loopback, this
body): the 100 ms rule peaked at about 1.1x the cap's 100 ms share on
macOS, idle and with every core busy, and 1.5-1.9x on Linux (a
python:3.12 container, at the lock and the 1.26.0 floor); the first
draft's one-second rule peaked at 5.5x and 6.5x. A 3x bound has room on
both sides. ``test_control_one_second_reads_burst``
is the positive control: the same harness, the first draft's read size,
must see a burst, or "no burst" below would pass on a harness that
cannot see one.
"""

import http.server
import socket
import threading
import time
from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest
from huggingface_hub import constants as hf_constants
from huggingface_hub import file_download, set_client_factory
from huggingface_hub.utils import _http as hf_http

MIB = 1024 * 1024
RATE = 2 * MIB
BLOCK = 16 * 1024
SNDBUF = 16 * 1024
RCVBUF = 64 * 1024
SKIP = 0.5  # initial kernel buffer fill
WINDOW = 0.1
MAX_WINDOW_MULTIPLE = 3.0
TIMER_JITTER = 0.05
# 1.75 s at the cap. At the first draft's one-second read size this is two
# reads, the second about 1 s in: what the kernel buffers do not already
# hold (about 0.4 MiB here) goes out at line rate, well after SKIP.
BODY = b"\x5a" * (RATE + 3 * MIB // 2)


class _SendLog:
    """The server's view: one (seconds since first write, bytes) per block."""

    def __init__(self) -> None:
        self.body = b""
        self.sends: list[tuple[float, int]] = []


@pytest.fixture
def send_log() -> Iterator[tuple[_SendLog, str]]:
    """A loopback server that paces itself only by what the socket accepts."""
    log = _SendLog()

    class _Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.connection.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, SNDBUF)
            self.send_response(200)
            self.send_header("Content-Length", str(len(log.body)))
            self.send_header("Content-Type", "application/octet-stream")
            self.end_headers()
            start = time.monotonic()
            for offset in range(0, len(log.body), BLOCK):
                block = log.body[offset : offset + BLOCK]
                self.wfile.write(block)
                log.sends.append((time.monotonic() - start, len(block)))

        def log_message(self, format: str, *args: object) -> None:
            return None

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    server.daemon_threads = True
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield log, f"http://127.0.0.1:{server.server_address[1]}/weights.bin"
    finally:
        server.shutdown()
        server.server_close()


@pytest.fixture
def bare_session() -> Iterator[None]:
    # Private read: restore whatever factory was installed, not an assumed default.
    previous = hf_http._GLOBAL_CLIENT_FACTORY
    transport = httpx.HTTPTransport(socket_options=[(socket.SOL_SOCKET, socket.SO_RCVBUF, RCVBUF)])
    set_client_factory(lambda: httpx.Client(transport=transport, trust_env=False, timeout=30))
    try:
        yield
    finally:
        set_client_factory(previous)


def _capped_read(log: _SendLog, url: str, target: Path, chunk_size: int) -> float:
    """Read ``log.body`` through the real client and the real capped bar; return elapsed."""
    from llm_preserver.hub.throttled_bar import download_bar_class, make_throttle
    from llm_preserver.rate import MaxRate

    throttle = make_throttle(MaxRate(RATE, "2M"), clock=time.monotonic, sleep=time.sleep)
    bar = download_bar_class(None, throttle)
    hf_constants.DOWNLOAD_CHUNK_SIZE = chunk_size  # the caller's monkeypatch restores it
    with target.open("wb") as out:
        start = time.monotonic()
        file_download.http_get(url, out, expected_size=len(log.body), tqdm_class=bar)
        elapsed = time.monotonic() - start
    assert target.read_bytes() == log.body
    return elapsed


def _windows_after_skip(log: _SendLog) -> dict[int, int]:
    """Bytes the server sent per 100 ms window, from ``SKIP`` on."""
    windows: dict[int, int] = {}
    for at, n in log.sends:
        if at >= SKIP:
            windows[int(at / WINDOW)] = windows.get(int(at / WINDOW), 0) + n
    return windows


def _peak_multiple(windows: dict[int, int]) -> float:
    return max(windows.values()) / (RATE * WINDOW)


def _profile(windows: dict[int, int]) -> str:
    return " ".join(f"{windows.get(i, 0) // 1024}K" for i in range(min(windows), max(windows) + 1))


def test_a_capped_read_never_lets_the_sender_burst_past_3x_the_cap_in_100_ms(
    send_log: tuple[_SendLog, str],
    bare_session: None,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Criterion 12 (amended): reads of 100 ms of the cap keep every send window near the cap."""
    from llm_preserver.hub.http_path import chunk_size_for

    log, url = send_log
    log.body = BODY
    monkeypatch.setattr(hf_constants, "DOWNLOAD_CHUNK_SIZE", hf_constants.DOWNLOAD_CHUNK_SIZE)
    chunk = chunk_size_for(RATE)

    elapsed = _capped_read(log, url, tmp_path / "weights.bin", chunk)

    # The read was paced at all: without this, a broken throttle reading at
    # line rate would finish before SKIP and leave nothing to measure.
    assert elapsed >= (len(log.body) - chunk) / RATE - TIMER_JITTER
    windows = _windows_after_skip(log)
    assert sum(windows.values()) >= len(log.body) // 4, _profile(windows)
    peak = _peak_multiple(windows)
    assert peak <= MAX_WINDOW_MULTIPLE, (
        f"chunk {chunk} B: a 100 ms send window reached {peak:.1f}x the cap's share; "
        f"per-window KiB after {SKIP}s: {_profile(windows)}"
    )


def test_control_one_second_reads_burst(
    send_log: tuple[_SendLog, str],
    bare_session: None,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The harness can see a burst: the first draft's one-second read exceeds the bound."""
    log, url = send_log
    log.body = BODY  # the same body as above: only the read size differs
    monkeypatch.setattr(hf_constants, "DOWNLOAD_CHUNK_SIZE", hf_constants.DOWNLOAD_CHUNK_SIZE)

    _capped_read(log, url, tmp_path / "weights.bin", RATE)

    windows = _windows_after_skip(log)
    assert sum(windows.values()) >= len(log.body) // 4, _profile(windows)
    assert _peak_multiple(windows) > MAX_WINDOW_MULTIPLE, _profile(windows)
