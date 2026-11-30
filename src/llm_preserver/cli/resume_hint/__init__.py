"""Compose copy-paste ``pull`` commands for a human left without one.

Three composers, one quoting path. Split into a package at the
file-size cap (spec 0028, pass 0); the public surface is unchanged —
import from ``llm_preserver.cli.resume_hint`` as before.

- ``command``: ``_compose_pull_command``, the shared validation and
  scrub-then-quote every composer goes through.
- ``resume``: the spec 0007 continue-this-pull hint.
- ``recovery``: the spec 0020 ``--refresh-docs`` and spec 0027
  ``--replace`` recovery lines printed under a planning stop, and the
  spec 0028 uncapped command for a file over the plain-HTTP limit, and
  the spec 0029 same-pull-without-the-cap command.
"""

from .command import _compose_pull_command
from .recovery import (
    DEFERRED_LEAD_IN,
    DOC_REFRESH_LEAD_IN,
    PLAN_DEFERRED_LEAD_IN,
    REPLACE_LEAD_IN,
    RERUN_CAPPED_LEAD_IN,
    RERUN_UNCAPPED_LEAD_IN,
    UNCAPPED_LEAD_IN,
    compose_doc_refresh_hint,
    compose_replace_hint,
    compose_uncapped_recovery,
    compose_uncapped_rerun,
)
from .resume import RESUME_HINT_LEAD_IN, compose_resume_hint

__all__ = [
    "DEFERRED_LEAD_IN",
    "DOC_REFRESH_LEAD_IN",
    "PLAN_DEFERRED_LEAD_IN",
    "REPLACE_LEAD_IN",
    "RERUN_CAPPED_LEAD_IN",
    "RERUN_UNCAPPED_LEAD_IN",
    "RESUME_HINT_LEAD_IN",
    "UNCAPPED_LEAD_IN",
    "_compose_pull_command",
    "compose_doc_refresh_hint",
    "compose_replace_hint",
    "compose_resume_hint",
    "compose_uncapped_recovery",
    "compose_uncapped_rerun",
]
