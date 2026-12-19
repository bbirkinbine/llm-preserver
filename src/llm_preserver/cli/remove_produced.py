"""``remove @NAMESPACE/NAME --version N``: the CLI half (spec 0036 criterion 20).

A produced version is removed whole, so the flag rules are strict: an
``@`` id needs ``--version``, ``--version`` belongs only to an ``@`` id,
and neither file patterns nor ``--allow-partly-paired`` apply to a
version. Each misuse is refused at exit 2 naming the flag, before the
archive is read. The preview and result lines name the version
``@NAMESPACE/NAME v<N>``; the confirm contract and the re-run hint are
``remove``'s own.
"""

from pathlib import Path

import typer

from llm_preserver.archive import PRODUCED_PREFIX, ArchiveError
from llm_preserver.cli.app import fail
from llm_preserver.layout import UnmigratedArchiveError
from llm_preserver.produced.walk import version_label
from llm_preserver.pull_preflight import human_size
from llm_preserver.remove import RemoveError, RemovePlan, RemoveUserError
from llm_preserver.remove.produced import VersionNotFound, plan_version_removal
from llm_preserver.render import clean_text


def _refuse(message: str) -> typer.Exit:
    """Print one scrubbed error line to stderr; the caller raises the exit 2."""
    typer.echo(f"error: {clean_text(message, single_line=True)}", err=True)
    return typer.Exit(code=2)


def check_version_flags(
    model_id: str, version: int | None, patterns: list[str], *, allow_partly_paired: bool
) -> None:
    """Refuse ``--version`` misuse, alone or with a hub-only flag, at exit 2, naming the flag.

    Args:
        model_id: The id argument.
        version: The ``--version`` value, or None.
        patterns: The ``--include`` patterns.
        allow_partly_paired: Whether ``--allow-partly-paired`` was given.

    Raises:
        typer.Exit: Exit 2 for an ``@`` id without ``--version``,
            ``--version`` on a hub id, or patterns or
            ``--allow-partly-paired`` on a version.
    """
    if not model_id.startswith(PRODUCED_PREFIX):
        if version is not None:
            raise _refuse(
                f"--version applies only to a produced @NAMESPACE/NAME id; {model_id} is a "
                "hub model, so drop --version (use --include to remove some of its files)"
            )
        return
    if version is None:
        raise _refuse(
            f"{model_id} is a produced id: name the version to remove with --version N "
            "(a version is removed whole; see 'show' for its versions)"
        )
    if version < 1:
        raise _refuse(f"--version must be 1 or more, got {version}")
    if patterns:
        raise _refuse(
            "--include does not apply to a produced version: a version changes only by "
            f"being removed whole, so drop --include and run 'remove {model_id} --version "
            f"{version}'"
        )
    if allow_partly_paired:
        raise _refuse(
            "--allow-partly-paired does not apply to a produced version: a version a pairing "
            "uses is never removed, so drop the flag"
        )


def plan_produced_removal(path: Path, model_id: str, version: int) -> RemovePlan:
    """Plan a version's removal, mapping each fault to its exit code.

    Args:
        path: The archive root.
        model_id: The ``@NAMESPACE/NAME`` id.
        version: The version to remove.

    Returns:
        The plan.

    Raises:
        typer.Exit: Exit 2 for an unknown version (listing the id's
            versions), a version another recipe pins, or an unmigrated
            archive; exit 1 for an archive or read fault.
    """
    try:
        return plan_version_removal(path, model_id, version)
    except VersionNotFound as exc:
        typer.echo(
            clean_text(
                f"error: no version v{exc.version} of {exc.produced_id} in {path}",
                single_line=True,
            ),
            err=True,
        )
        if exc.existing:
            typer.echo("archived versions:", err=True)
            for number in exc.existing:
                label = version_label(exc.produced_id, number)
                typer.echo(clean_text(f"  {label}", single_line=True), err=True)
        raise typer.Exit(code=2) from None
    except (RemoveUserError, UnmigratedArchiveError) as exc:
        raise _refuse(str(exc)) from exc
    except (RemoveError, ArchiveError) as exc:
        raise fail(str(exc)) from exc


def _label(plan: RemovePlan) -> str:
    return f"{plan.model_id} v{plan.version}"


def print_version_preview(plan: RemovePlan) -> None:
    """Show what removing the version deletes: its files, record and recipe."""
    typer.echo(clean_text(_label(plan), single_line=True))
    for planned in plan.files:
        size = human_size(planned.size) if planned.size is not None else "size unknown"
        kind = "  (recipe copy)" if planned.recipe_copy else ""
        typer.echo(clean_text(f"  {planned.path}   {size}{kind}", single_line=True))
    if not plan.record_readable:
        typer.echo("  (record or recipe unreadable or newer; files read from disk)")
    noun = "file" if len(plan.files) == 1 else "files"
    typer.echo(
        clean_text(
            f"deletes the version whole: {len(plan.files)} {noun} "
            f"({human_size(plan.total_size)}), its record and its recipe",
            single_line=True,
        )
    )


def version_result_line(plan: RemovePlan) -> str:
    """The audit-trail line printed after a version is removed."""
    noun = "file" if len(plan.files) == 1 else "files"
    return f"removed {_label(plan)} ({len(plan.files)} {noun}, {human_size(plan.total_size)})"
