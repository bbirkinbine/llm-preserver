"""The real-client probe for the plain-HTTP limit tests (specs 0028, 0029).

Plain helpers, no fixtures, like ``hf_offline_shapes.py``, which this
builds on. Moved out of ``test_cli_pull_max_rate_http_limit_stop.py``
(spec 0029) so the convergence test drives the same endpoint. The REAL
``HubClient`` runs offline against ``MultiFileEndpoint``; metadata is
canned in hub order; the throttle runs on a ``SteppingClock``, so no
real time passes. Callers patch ``MAX_HTTP_DOWNLOAD_SIZE`` down to
``LIMIT`` so the bodies stay tiny.
"""

import hashlib

import httpx
from hf_offline_shapes import COMMIT
from hf_offline_shapes import REPO_ID as PROBE_REPO
from huggingface_hub import constants as hf_constants
from progress_cli_shapes import reset_cli_logging, runner
from throttle_shapes import SteppingClock

import llm_preserver.hub as hub
from llm_preserver.cli import app
from llm_preserver.hub import RepoFile, RepoInfo

LIMIT = 50
CAP = "100K"
BIG = "weights/big.gguf"
ODD = "weights/model[1].gguf"


def three_files(big=BIG):
    return {
        "weights/a.gguf": b"a" * 10,
        big: b"b" * (LIMIT + 50),
        "weights/c.gguf": b"c" * 10,
        # Outside ``weights/*``: keeps the every-weight confirmation out of the way.
        "other/unselected.gguf": b"u" * 10,
    }


class MultiFileEndpoint:
    """Serve HEAD and GET for several files at ``COMMIT``; refuse anything else."""

    def __init__(self, files):
        self.files = files
        self.gets: list[str] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        prefix = f"/{PROBE_REPO}/resolve/{COMMIT}/"
        path = request.url.path.removeprefix(prefix)
        if not request.url.path.startswith(prefix) or path not in self.files:
            return httpx.Response(404, headers={"X-Error-Code": "EntryNotFound"})
        body = self.files[path]
        headers = {
            hf_constants.HUGGINGFACE_HEADER_X_REPO_COMMIT: COMMIT,
            "ETag": f'"{hashlib.sha256(body).hexdigest()}"',
            hf_constants.HUGGINGFACE_HEADER_X_LINKED_SIZE: str(len(body)),
        }
        if request.method == "HEAD":
            return httpx.Response(200, headers=headers)
        self.gets.append(path)
        return httpx.Response(200, headers=headers, content=body)


def install_probe(monkeypatch, files, undeclared=(BIG, ODD)):
    """The real client, metadata canned in hub order, throttle on a stepping clock.

    Paths in ``undeclared`` are listed with no size; the endpoint's HEAD
    still declares their real size, so the client can refuse them.
    """
    import llm_preserver.cli as cli_module

    class Probe(hub.HubClient):
        def repo_info(self, repo_id, revision=None):
            return RepoInfo(
                commit=COMMIT,
                files=[
                    RepoFile(
                        path=p,
                        size=None if p in undeclared else len(b),
                        sha256=hashlib.sha256(b).hexdigest(),
                    )
                    for p, b in files.items()
                ],
                base_model=None,
                pipeline_tag="text-generation",
                license="apache-2.0",
            )

    clock = SteppingClock()
    monkeypatch.setattr(
        cli_module,
        "HubClient",
        lambda *a, **kw: Probe(*a, clock=clock.now, sleep=clock.sleep, **kw),
    )


def probe_pull(argv):
    reset_cli_logging()
    return runner.invoke(app, argv)


def capped_argv(archive, *extra):
    return ["pull", PROBE_REPO, str(archive), "--include", "weights/*", "--yes", *extra]
