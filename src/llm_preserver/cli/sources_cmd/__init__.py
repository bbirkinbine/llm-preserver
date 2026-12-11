"""The ``sources`` command group (spec 0031): ``add``, ``sync``, ``pin``, ``list``.

Every command takes the archive path last (``LLM_PRESERVER_ARCHIVE``
fallback), supports ``--json`` (one ADR 0005 envelope on stdout, JSON
lines on stderr), never prompts, and exits with the same code with or
without ``--json``.

``URL_POLICY`` is the seam tests patch to admit ``file://`` upstreams;
the commands read it from this package at call time, like
``cli.HubClient``. It is not a flag: users get HTTPS only.
"""

from llm_preserver.cli.app import app
from llm_preserver.sources.urls import UrlPolicy

from . import add, list_cmd, pin, sync  # noqa: F401  (importing registers the commands)
from .output import sources_app

URL_POLICY = UrlPolicy()
"""HTTPS-only; read at call time by every ``sources`` command."""

app.add_typer(sources_app, name="sources")

__all__ = ["URL_POLICY", "sources_app"]
