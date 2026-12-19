"""The pairings ``show`` lists for a hub model or a produced version (specs 0033, 0037).

Moved out of :mod:`llm_preserver.cli.show_cmd` so ``show @NAMESPACE/NAME``
(:mod:`llm_preserver.cli.show_produced`, which ``show_cmd`` imports) can
list a version's pairings the same way. Each pairing prints its
filed-under id and pairing id, its state (``proven`` or ``recorded``,
plus ``closure incomplete``), its latest test result, its engine and
dependencies, and the role of each file of the shown model or version.
A file target is hub (``OWNER/REPO/PATH``) or produced
(``@NAMESPACE/NAME/v<N>/PATH``); either may appear in any pairing.
Reads only.
"""

from collections.abc import Sequence

import typer

from llm_preserver.cli.pairing_marks import NEWER, UNKNOWN, last_test_line
from llm_preserver.cli.shard_text import partly_paired_lines
from llm_preserver.coverage import ShardSet
from llm_preserver.pairings.index import IndexedPairing, PairingIndex, UnreadablePairing
from llm_preserver.pairings.partly_paired import partly_paired_of
from llm_preserver.references import parse_file_target
from llm_preserver.render import clean_text


def echo_pairings(
    index: PairingIndex | None, note: str | None, model_id: str, shard_sets: Sequence[ShardSet]
) -> None:
    """List every pairing that references ``model_id``'s files, companions included.

    Derived by scanning ``pairings/`` (reverse links are never stored).
    A pairing filed under the model that cannot be read is listed as
    ``unknown (unreadable)``, a newer-schema one as ``newer pairing``.
    Prints nothing when no pairing references the model, plus a note
    when some pairings could not be read.

    Args:
        index: The archive's pairings, or None when they could not be read.
        note: What :func:`~.pairing_marks.read_pairings` said about the rest.
        model_id: The hub model's ``<creator>/<model>`` id.
        shard_sets: The model's shard sets.
    """
    found = [] if index is None else index.referencing_model(model_id)
    unread = [] if index is None else index.unread_filed_under(model_id)
    if found or unread:
        typer.echo("Pairings referencing this model:")
        for entry in found:
            for line in pairing_lines(entry, model_id, shard_sets):
                typer.echo(clean_text(line, single_line=True))
        for skipped in unread:
            typer.echo(clean_text(unread_line(skipped), single_line=True))
    if note:
        typer.echo(note)


def pairing_lines(entry: IndexedPairing, home: str, shard_sets: Sequence[ShardSet]) -> list[str]:
    """One pairing: id, state, latest test, engine, dependencies, and what it uses of ``home``.

    That is ``home``'s files by role, then an advisory per shard set of
    ``home`` the pairing names only in part (spec 0042).

    Args:
        entry: The pairing.
        home: Whose files get a role line: a hub ``<owner>/<repo>``, or
            a produced version ``@NAMESPACE/NAME/v<N>`` (compared
            ignoring case).
        shard_sets: ``home``'s shard sets; empty when its record cannot
            be read.

    Returns:
        The lines, unindented first line ``- <filed-under>/<id>  <state>``.
    """
    state = entry.tests.state
    if entry.closure_incomplete:
        state += ", closure incomplete"
    pairing = entry.pairing
    lines = [
        f"- {entry.model_id}/{entry.id}  {state}",
        f"  {last_test_line(entry.tests)}",
        f"  engine: {pairing.engine.target} @ {pairing.engine.pin}",
    ]
    lines += [f"  depends: {ref.target} @ {ref.pin}" for ref in pairing.depends]
    for paired in pairing.files:
        owner, file_path = parse_file_target(paired.ref.target)
        if owner.casefold() == home.casefold():
            lines.append(f"  {paired.role}: {file_path}")
    partly = partly_paired_of(home, entry.paths_in(home), shard_sets)
    return lines + [f"  {line}" for line in partly_paired_lines(partly)]


def unread_line(skipped: UnreadablePairing) -> str:
    """``- <filed-under>/<id>  unknown (unreadable)`` or ``... newer pairing``."""
    state = NEWER if skipped.newer else f"{UNKNOWN} (unreadable)"
    return f"- {skipped.model_id}/{skipped.id}  {state}"
