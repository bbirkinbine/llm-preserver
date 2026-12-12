"""``show @NAMESPACE/NAME``: every version of a produced id (spec 0036 criterion 18).

For each version: its recipe SHA-256, the pinned inputs, the tool URL
and commit, the command verbatim, the configs, the auxiliary inputs
(marked "not stored"), the reproducibility claim, the note, the input
licenses as the recipe carries them, and the version's files. A version
this tool cannot read is named with the reason (a newer one says to
upgrade). An id the archive does not hold fails as an unknown hub model
does. Reads only; never writes.
"""

from pathlib import Path

import typer

from llm_preserver.cli.app import fail
from llm_preserver.produced.ids import ProducedId, produced_ids
from llm_preserver.produced.index import IndexedVersion, UnreadableVersion, scan_recipes
from llm_preserver.produced.recipe import Recipe
from llm_preserver.pull_preflight import human_size
from llm_preserver.render import clean_text


def show_produced(path: Path, target: str) -> None:
    """Print every version of the produced id ``target``.

    Args:
        path: The archive root (already checked readable).
        target: The ``@NAMESPACE/NAME`` argument.

    Raises:
        typer.Exit: Exit 1 for a malformed id or one the archive does
            not hold, spelled exactly (as ``show`` exits for an unknown
            hub model).
    """
    try:
        produced_id = ProducedId.parse(target)
    except ValueError as exc:
        raise fail(f"{exc}, got {target!r}") from exc
    if produced_id not in produced_ids(path):
        raise fail(f"no produced versions for {target} in {path}")
    index = scan_recipes(path, produced_id)
    entries: list[IndexedVersion | UnreadableVersion] = [*index.versions, *index.unreadable]
    if not entries:
        raise fail(f"no produced versions for {target} in {path}")
    typer.echo(f"# {produced_id}")
    for entry in sorted(entries, key=lambda item: item.version):
        typer.echo("")
        lines = (
            _version_lines(entry)
            if isinstance(entry, IndexedVersion)
            else [
                f"## v{entry.version}  {'newer, not shown' if entry.newer else 'unreadable'}",
                f"  {entry.error}",
            ]
        )
        for line in lines:
            typer.echo(clean_text(line, single_line=True))


def _version_lines(entry: IndexedVersion) -> list[str]:
    """One readable version: recipe, then files."""
    lines = [f"## v{entry.version}", f"  recipe sha256: {entry.recipe_sha256}"]
    lines += _recipe_lines(entry.recipe)
    lines.append("  files:")
    for artifact in entry.record.artifacts:
        for item in artifact.files:
            size = human_size(item.size) if item.size is not None else "size unknown"
            lines.append(f"    {item.path}  {size}  sha256 {item.sha256 or 'none'}")
    return lines


def _recipe_lines(recipe: Recipe) -> list[str]:
    """The recipe's fields, one per line; the command keeps its own lines."""
    lines = ["  inputs:"]
    for item in recipe.inputs:
        via = f"  (of {item.version.target}, recipe {item.version.pin})" if item.version else ""
        lines.append(f"    {item.file.target}  sha256 {item.file.pin}{via}")
    lines.append(f"  tool: {recipe.tool.target} @ {recipe.tool.pin}")
    command = recipe.command.splitlines() or [""]
    lines.append(f"  command: {command[0]}")
    lines += [f"           {line}" for line in command[1:]]
    lines.append("  configs:" if recipe.configs else "  configs: none")
    lines += [f"    {config.name}  sha256 {config.sha256}" for config in recipe.configs]
    lines.append("  auxiliary inputs:" if recipe.aux else "  auxiliary inputs: none")
    lines += [
        f"    {aux.name}  {human_size(aux.size)}  sha256 {aux.sha256}  not stored"
        for aux in recipe.aux
    ]
    lines.append(f"  reproducible: {recipe.reproducible}")
    if recipe.note is not None:
        lines.append(f"  note: {recipe.note}")
    lines.append("  input licenses:" if recipe.licenses else "  input licenses: none recorded")
    for lic in recipe.licenses:
        via = f" (via {lic.via})" if lic.via else ""
        lines.append(f"    {lic.model_id}: {lic.license or 'none recorded'}{via}")
    return lines
