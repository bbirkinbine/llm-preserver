"""Validate the commit the hub resolved a ``--revision`` to (spec 0024).

Extracted from ``client`` (spec 0028, pass 0) at the file-size cap. Only
the real client calls it, right after ``model_info(..., revision=...)``;
it imports nothing from the hub package's ``__init__`` so the client can
import it without a cycle.
"""

import re

from llm_preserver.hub.errors import PullHubError
from llm_preserver.render import clean_text
from llm_preserver.revision import is_full_sha

# The hub answers with lowercase hex (``ModelInfo.sha``: "Repo SHA at
# this particular revision" — huggingface_hub v1.33.0 reference,
# https://huggingface.co/docs/huggingface_hub/v1.33.0/en/package_reference/hf_api,
# retrieved 2026-10-20, Apache-2.0); anything else is refused before it
# can be printed, composed into a command, or pinned (spec 0024).
_RESOLVED_SHA_RE = re.compile(r"[0-9a-f]{40}")


def require_resolved_commit(repo_id: str, requested: str, sha: str) -> None:
    """Refuse a revision answer that is not a usable immutable pin.

    Args:
        repo_id: The repo the request named (for the message).
        requested: The revision as requested.
        sha: The commit the hub returned for it.

    Raises:
        PullHubError: ``sha`` is not 40 lowercase hex, or the request
            was itself a full SHA and the hub answered with another.
    """
    if _RESOLVED_SHA_RE.fullmatch(sha) is None:
        raise PullHubError(
            f"hub resolved revision {clean_text(requested, single_line=True)!r} of {repo_id} "
            f"to {clean_text(sha, single_line=True)!r}, not a full commit hash: retry later"
        )
    if is_full_sha(requested) and requested.lower() != sha:
        raise PullHubError(
            f"hub answered commit {requested} of {repo_id} with a different commit {sha}: "
            "retry later"
        )
