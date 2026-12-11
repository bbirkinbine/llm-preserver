"""The ``sources`` refusals, one class per exit code (spec 0031 criterion 9b).

Every refusal carries its exit code and the ``next`` commands that
recover from it, so the CLI renders the ADR 0005 envelope without
re-deciding either. Messages never carry URL userinfo: whoever builds
one from a URL redacts it first, and the envelope redacts again at
render time.
"""

from llm_preserver.envelope import NextCommand


class SourceError(Exception):
    """A ``sources`` command could not do what it was asked.

    Attributes:
        exit_code: The process exit code (the fault domain).
        next_steps: Recovery commands for the envelope's ``next``.
    """

    exit_code = 1

    def __init__(self, message: str, *, next_steps: list[NextCommand] | None = None) -> None:
        super().__init__(message)
        self.next_steps: list[NextCommand] = list(next_steps or [])


class SourceArchiveError(SourceError):
    """Archive or usage fault (exit 1): not an archive, a refused marker,
    a ``sources.json`` this tool cannot read or that is newer."""

    exit_code = 1


class SourceUserError(SourceError):
    """User-input fault (exit 2): a refused URL, an undeclared ``--url``."""

    exit_code = 2


class SourceEnvError(SourceError):
    """Local-environment fault (exit 3): git missing or too old, a host
    unreachable, a timeout, or the repo's claim held by another run."""

    exit_code = 3


class SourceClaimHeldError(SourceEnvError):
    """Another run holds this repo's claim (exit 3).

    Separate from other local faults because it says nothing about the
    upstream: ``sources sync`` never records it as a sync failure (spec
    0034 review decision).
    """


class SourceFetchError(SourceError):
    """Remote-side fault (exit 4): a fetch that failed for any other reason."""

    exit_code = 4


class SourceIntegrityError(SourceError):
    """Integrity fault (exit 5): a bare repo altered outside this tool,
    such as a config key it never writes or an alternates file."""

    exit_code = 5
