"""Fault-domain errors and the hub-exception mapping.

Mapping is by typed exception class and status code, never by message
string (spec 0003, Notes → Logging); the two client failures that have
no type of their own are in ``hub.untyped_errors``. Messages carry the upstream
error text and a next step, but never the request, headers, or token.

Exception hierarchy and status codes were first verified against
``huggingface_hub`` 1.23.0, then requalified on 2026-09-21 against the
supported 1.26.0 floor and then-locked 1.32.0 client, and on
2026-10-08 against the locked 1.33.0 client. The official Apache-2.0
API source is https://huggingface.co/docs/huggingface_hub/package_reference/hf_api;
full provenance is pinned in spec 0022.
"""

import httpx
from huggingface_hub import errors as hf_errors


class PullError(Exception):
    """Base class for pull failures; subclassed per fault domain."""


class PullUserError(PullError):
    """User-input fault: unknown repo/revision/file, gated repo, bad flags."""


class PullInvalidIdError(PullUserError):
    """The repo id's shape was rejected client-side (spec 0011).

    Same fault domain and exit code as ``PullUserError``; the subclass
    lets the CLI add the Ollama-shape hint (spec 0013) to exactly this
    failure — the typed id never reached the network.
    """


class PullHttpLimitError(PullUserError):
    """A capped pull meets the client's plain-HTTP size limit (spec 0028).

    Same fault domain and exit code as ``PullUserError``. Raised at
    planning for every file whose declared size is over the limit, and
    at transfer time for the one file whose undeclared size the client
    refused. Like spec 0027's carrier it names the files: the CLI
    composes one command per file that pulls it uncapped, and only the
    raiser knows which files they were.

    Spec 0029: a capped pull now defers declared over-limit files, and
    raises this only when deferral would leave no weight to fetch. That
    refusal sets ``rerun_uncapped``: its recovery is the same pull
    without the cap, not one command per file.

    Attributes:
        paths: The refused files' paths in the hub repo, in plan order.
        rerun_uncapped: Recover by re-running the whole pull uncapped
            (the spec 0029 docs-only refusal); False for the
            undeclared-size transfer-time stop.
    """

    def __init__(
        self, message: str, paths: tuple[str, ...], *, rerun_uncapped: bool = False
    ) -> None:
        super().__init__(message)
        self.paths = paths
        self.rerun_uncapped = rerun_uncapped


class PullEnvError(PullError):
    """Local-environment fault: network unreachable, disk full, offline mode."""


class PullHubError(PullError):
    """Hub-side fault: 5xx responses, rate limiting, maintenance."""


class PullIntegrityError(PullError):
    """Integrity fault: SHA256 mismatch, or a payload-immutability conflict."""


class PullDocRefreshError(PullIntegrityError):
    """A *documentation* file changed upstream (spec 0020).

    Same fault domain and exit code as ``PullIntegrityError``; the
    subclass exists so the CLI can append the exact ``pull ...
    --refresh-docs`` command that resolves it, exactly as
    ``PullInvalidIdError`` carries the Ollama-shape hint. Raised only by
    the doc branch of the payload-immutability stop — a changed *weight*
    stays a plain ``PullIntegrityError`` with no way out, and dispatch
    keys on this type rather than on the message text.
    """


class PullReplaceableError(PullIntegrityError):
    """A non-weight, non-doc file changed upstream (spec 0027).

    Same fault domain and exit code as ``PullIntegrityError``. Unlike
    spec 0020's type-only carrier it carries ``hub_path``: the CLI
    composes ``pull ... --replace '<path>'``, and only planning knows
    which file conflicted.

    Attributes:
        hub_path: The conflicting file's path in the hub repo, which is
            what ``--replace`` patterns match.
    """

    def __init__(self, message: str, hub_path: str) -> None:
        super().__init__(message)
        self.hub_path = hub_path


def _server_message(exc: hf_errors.HfHubHTTPError) -> str:
    """Render the hub's own error text, never the request or headers."""
    return exc.server_message or "no server message"


def map_hub_exception(exc: Exception) -> PullError:
    """Map a hub-client exception to its fault-domain ``Pull*Error``.

    Args:
        exc: The exception raised by ``huggingface_hub`` or ``httpx``.

    Returns:
        The fault-domain exception to raise in its place.
    """
    if isinstance(
        exc,
        (
            # GatedRepoError subclasses RepositoryNotFoundError; 401s
            # also surface as RepositoryNotFoundError by upstream
            # design. RemoteEntryNotFoundError is the file-404 error.
            hf_errors.RepositoryNotFoundError,
            hf_errors.RevisionNotFoundError,
            hf_errors.RemoteEntryNotFoundError,
        ),
    ):
        return PullUserError(
            f"repo, revision, or file not found (or access not granted): {exc}; "
            "check the repo id, and for gated/private repos log in with `hf auth login`"
        )
    if isinstance(exc, hf_errors.HFValidationError):
        # The id never reached the network: the client-side validator
        # rejected its shape (e.g. an Ollama `name:tag` pasted where a
        # hub `<org>/<name>` id is expected — spec 0011). A user-input
        # fault (exit 2), not an environment failure; point at the
        # deterministic recovery path.
        return PullInvalidIdError(
            f"not a valid Hugging Face repo id (expected '<org>/<name>'): {exc}; "
            "search the hub for the model by name with `llm-preserver discover <query>`"
        )
    if isinstance(exc, hf_errors.HfHubHTTPError):
        status = exc.response.status_code if exc.response is not None else None
        if status == 429:
            return PullHubError("hub is rate limiting requests (HTTP 429): wait and retry later")
        return PullHubError(
            f"hub-side failure (HTTP {status}): {_server_message(exc)}; retry later"
        )
    if isinstance(exc, hf_errors.OfflineModeIsEnabled):
        return PullEnvError(f"hub client is in offline mode: {exc}; unset HF_HUB_OFFLINE and retry")
    if isinstance(exc, httpx.TransportError):
        return PullEnvError(
            f"network failure talking to the hub: {exc}; check your connection and retry"
        )
    return PullEnvError(f"local environment failure ({type(exc).__name__}): {exc}")


# Every exception family the real client is expected to raise; anything
# outside this tuple is a bug and propagates unmapped. Order-insensitive
# (map_hub_exception checks the most specific classes first).
MAPPED_EXCEPTIONS = (
    hf_errors.HfHubHTTPError,
    hf_errors.OfflineModeIsEnabled,
    # A ValueError subclass the id validator raises before any request;
    # not caught by the HTTP/OS families above, so it must be listed
    # explicitly or it escapes unmapped as a Traceback (spec 0011).
    hf_errors.HFValidationError,
    httpx.HTTPError,
    OSError,
)
