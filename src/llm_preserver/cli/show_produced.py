"""``show @NAMESPACE/NAME``: every version of a produced id (spec 0036 criterion 18).

For each version: its recipe SHA-256, the pinned inputs, the tool URL
and commit, the command verbatim, the configs, the auxiliary inputs
(each marked "stored" with its path under ``recipe/auxiliary/``, or "not
stored", spec 0038), the reproducibility claim, the note, the input
licenses as the recipe carries them with the license files copied into
the version (model, stored path, and ``via`` the version a carried copy
came through), the lineage walk back to hub roots with its verdict
(spec 0039), the version's files, its shard sets (spec 0041), and the
pairings that use a file of the version (spec 0037 criterion 8), filed
under the id or under a hub model that pairs it as a companion, each
with its state. A version this tool cannot read is named with the
reason (a newer one says to upgrade). Pairings filed under the id that
cannot be read are listed after the versions, since any of them may
use any version. An id the archive does not hold fails as an unknown hub model
does. Reads only; never writes.
"""

from pathlib import Path

import typer

from llm_preserver.cli.pairing_marks import UNKNOWN, read_pairings
from llm_preserver.cli.read_result import ReadStop
from llm_preserver.cli.shard_text import set_lines
from llm_preserver.cli.show_lineage import lineage_lines
from llm_preserver.cli.show_pairings import pairing_lines, unread_line
from llm_preserver.coverage import ShardSet, shard_sets_of
from llm_preserver.pairings.index import PairingIndex
from llm_preserver.produced.chain_walk import LineageWalker
from llm_preserver.produced.ids import ProducedId, produced_ids
from llm_preserver.produced.index import IndexedVersion, UnreadableVersion, scan_recipes
from llm_preserver.produced.recipe import Recipe, stored_aux_rel
from llm_preserver.pull_preflight import human_size
from llm_preserver.render import clean_text


def show_produced(path: Path, target: str) -> None:
    """Print every version of the produced id ``target``.

    Args:
        path: The archive root (already checked readable).
        target: The ``@NAMESPACE/NAME`` argument.

    Raises:
        ReadStop: As :func:`find_versions`.
    """
    produced_id, entries = find_versions(path, target)
    pairings, note = read_pairings(path)
    walker = LineageWalker(path)
    typer.echo(f"# {produced_id}")
    for entry in entries:
        typer.echo("")
        shard_sets: list[ShardSet] = []
        if isinstance(entry, IndexedVersion):
            shard_sets = shard_sets_of(entry.record, entry.path)
            lines = _version_lines(entry, walker, shard_sets, pairings)
        else:
            lines = [
                f"## v{entry.version}  {'newer, not shown' if entry.newer else 'unreadable'}",
                f"  {entry.error}",
            ]
        lines += _version_pairings(pairings, produced_id, entry.version, shard_sets)
        for line in lines:
            typer.echo(clean_text(line, single_line=True))
    unread = [] if pairings is None else pairings.unread_filed_under(str(produced_id))
    if unread:
        typer.echo("")
        typer.echo("Pairings filed under this id that could not be read:")
        for skipped in unread:
            typer.echo(clean_text(unread_line(skipped), single_line=True))
    if note:
        typer.echo(note)


def find_versions(
    path: Path, target: str
) -> tuple[ProducedId, list[IndexedVersion | UnreadableVersion]]:
    """The produced id ``target`` names and its versions, readable or not, by ``N``.

    Args:
        path: The archive root.
        target: The ``@NAMESPACE/NAME`` argument.

    Raises:
        ReadStop: Exit 1 for a malformed id or one the archive does
            not hold, spelled exactly (as ``show`` exits for an unknown
            hub model).
    """
    try:
        produced_id = ProducedId.parse(target)
    except ValueError as exc:
        raise ReadStop(f"{exc}, got {target!r}") from exc
    entries: list[IndexedVersion | UnreadableVersion] = []
    if produced_id in produced_ids(path):
        index = scan_recipes(path, produced_id)
        entries = [*index.versions, *index.unreadable]
    if not entries:
        raise ReadStop(f"no produced versions for {target} in {path}")
    return produced_id, sorted(entries, key=lambda item: item.version)


def _version_pairings(
    index: PairingIndex | None, produced_id: ProducedId, version: int, shard_sets: list[ShardSet]
) -> list[str]:
    """The pairings that use a file of the version, wherever filed, with their state."""
    if index is None:
        return [f"  pairings: {UNKNOWN}"]
    found = index.referencing_version(str(produced_id), version)
    if not found:
        return ["  pairings: none"]
    home = f"{produced_id}/v{version}"
    lines = ["  pairings:"]
    for entry in found:
        lines += [f"    {line}" for line in pairing_lines(entry, home, shard_sets)]
    return lines


def _version_lines(
    entry: IndexedVersion,
    walker: LineageWalker,
    shard_sets: list[ShardSet],
    index: PairingIndex | None,
) -> list[str]:
    """One readable version: recipe, its lineage (spec 0039), then files and shard sets."""
    lines = [f"## v{entry.version}", f"  recipe sha256: {entry.recipe_sha256}"]
    lines += _recipe_lines(entry.recipe)
    lines += lineage_lines(*walker.walk(entry))
    lines.append("  files:")
    for artifact in entry.record.artifacts:
        for item in artifact.files:
            size = human_size(item.size) if item.size is not None else "size unknown"
            lines.append(f"    {item.path}  {size}  sha256 {item.sha256 or 'none'}")
    if shard_sets:
        lines.append("  shard sets:")
        home = f"{entry.produced_id}/v{entry.version}"
        for line, note in set_lines(shard_sets, index, home):
            lines.append(f"    {line}")
            if note is not None:
                lines.append(f"      {note}")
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
        f"    {aux.name}  {human_size(aux.size)}  sha256 {aux.sha256}  "
        + (f"stored  {stored_aux_rel(aux.name)}" if aux.stored else "not stored")
        for aux in recipe.aux
    ]
    lines.append(f"  reproducible: {recipe.reproducible}")
    if recipe.note is not None:
        lines.append(f"  note: {recipe.note}")
    lines.append("  input licenses:" if recipe.licenses else "  input licenses: none recorded")
    for lic in recipe.licenses:
        via = f" (via {lic.via})" if lic.via else ""
        lines.append(f"    {lic.model_id}: {lic.license or 'none recorded'}{via}")
    if recipe.license_files:
        lines.append("    license files:")
    for copy in recipe.license_files:
        carried = f"  via {copy.via}" if copy.via else ""
        lines.append(f"      {copy.model_id}  {copy.source_path}  {copy.stored_as}{carried}")
    return lines
