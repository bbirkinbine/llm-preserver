"""The ``--repo`` option and its ``--model`` alias (spec 0017).

ADR 0003 changed what a model directory *is*: one source repo, named
``<owner>/<repo>``. The scoping flag follows the vocabulary — it is
``--repo`` — but ``--model`` keeps working so an existing cron line or
script does not break on the rename.

Two separate Typer options rather than one option with two names: click
does not record *which* spelling was used, so a single two-name option
could neither print the deprecation note nor keep ``--help`` free of
the old name.
"""

from collections.abc import Callable

from llm_preserver.cli.read_result import ReadStop

ALIAS_NOTE = "note: --model is now --repo on this command; --model is still accepted"

_BOTH_GIVEN = (
    "--repo and --model are two spellings of the same option; "
    "pass one, not both "
    "(--model is the deprecated spelling)"
)


def resolve_repo_alias(
    repo: str | None, model: str | None, on_alias: Callable[[str], None]
) -> str | None:
    """Collapse ``--repo`` and its ``--model`` alias into one value.

    Passes the deprecation note on when the alias is used, so a
    run that already says ``--repo`` stays byte-identical to a scoped
    run from before the rename.

    Args:
        repo: The ``--repo`` value, or None.
        model: The deprecated ``--model`` value, or None.
        on_alias: Told the deprecation note when the alias is used.

    Returns:
        The scoping repo id, or None when neither was given.

    Raises:
        ReadStop: Exit 2 when both spellings are given — user input
            the command cannot resolve (spec 0009's exit-2 domain).
    """
    if repo is not None and model is not None:
        raise ReadStop(_BOTH_GIVEN, exit_code=2, prefix="error [user input]: ")
    if model is not None:
        on_alias(ALIAS_NOTE)
        return model
    return repo
