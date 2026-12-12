"""Typer CLI package: every command (init, status, show, pull, ..., pair, admit).

Split from a single ``cli.py`` at the 300-line rule. The public API is
unchanged: ``app`` (the Typer application, also the console-script
entry point) and ``HubClient`` (the seam tests monkeypatch to inject a
fake hub; the pull command resolves it through this module at call
time).
"""

from llm_preserver.hub import HubClient

from . import (  # noqa: F401  (importing registers the commands)
    admit_cmd,
    archive_cmds,
    discover_cmd,
    migrate_cmd,
    pair_cmd,
    pull_cmd,
    remove_cmd,
    sources_cmd,
    verify_cmd,
    views_cmd,
)
from .app import app

__all__ = ["HubClient", "app"]
