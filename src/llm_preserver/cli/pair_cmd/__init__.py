"""The ``pair`` command group: ``add`` and ``list`` (spec 0033), ``test`` (spec 0035).

A pairing records which engine commit ran which archived model files
with which launch line. Every command takes the archive path last
(``LLM_PRESERVER_ARCHIVE`` fallback), supports ``--json`` (one ADR 0005
envelope on stdout, JSON lines on stderr), never prompts, and exits
with the same code with or without ``--json``. The rendering plumbing
and the ``file://`` test seam (``cli.sources_cmd.URL_POLICY``) are the
``sources`` group's, reused.
"""

import typer

from llm_preserver.cli.app import app

pair_app = typer.Typer(
    name="pair",
    help="Record which engine commit ran which archived model files.",
    no_args_is_help=True,
    context_settings={"help_option_names": ["-h", "--help"]},
)

from . import add, list_cmd, loadtest  # noqa: E402, F401  (importing registers the commands)

app.add_typer(pair_app, name="pair")

__all__ = ["pair_app"]
