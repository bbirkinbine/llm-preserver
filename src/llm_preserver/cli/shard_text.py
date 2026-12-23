"""How the commands word shard sets: coverage (spec 0041) and pairings (specs 0042, 0043).

One wording for every command, so a set never reads differently by command.
Index names are hub text no record validator has checked: every line here
is cleaned before it is returned.
"""

from collections.abc import Sequence
from pathlib import PurePosixPath

from llm_preserver.archive import ModelSummary
from llm_preserver.coverage import ShardSet, shard_sets_of
from llm_preserver.envelope import redact_login
from llm_preserver.pairings.index import PairingIndex
from llm_preserver.pairings.naming import SetNaming, naming_of, note_of
from llm_preserver.pairings.partly_paired import PartlyPairedSet
from llm_preserver.render import clean_text
from llm_preserver.shard_sets import SHARD_RE, shard_number

_SOURCES = {
    "safetensors-index": "safetensors index",
    "gguf-split-count": "split.count",
    "filename": "filename-derived",
}
_STATE_WORDS = (("complete", "complete"), ("partial", "partial"), ("unrecognized", "uncounted"))
"""How ``status`` words each state, in the order it lists them."""

_MOST_MISSING = 10
"""How many missing names or number ranges one line spells out."""

_UNNAMED = "; no pairing names it (if the gap is meant, 'pair add --note' can record why)"


def coverage_suffix(summary: ModelSummary, index: PairingIndex | None, home: str) -> str:
    """What ``status`` appends to a model's completeness cell.

    Args:
        summary: The model's inventory summary.
        index: The archive's pairings, or None when they could not be read.
        home: The model id, or ``@NAMESPACE/NAME/v<N>``.

    Returns:
        Empty when every set is complete or there is none, else text
        starting with `` · ``.
    """
    if summary.record is None or summary.model_dir is None:
        return ""
    shard_sets = shard_sets_of(summary.record, summary.model_dir)
    lacking = [shard_set for shard_set in shard_sets if shard_set.state != "complete"]
    if not lacking:
        return ""
    uncounted = any(shard_set.state == "unrecognized" for shard_set in lacking)
    if len(lacking) == 1 and not uncounted:
        (only,) = lacking
        by_name = f" {_SOURCES['filename']}" if only.source == "filename" else ""
        paired = " (paired)" if naming_of(index, home, only).pairings else ""
        return f" · {only.archived}/{only.required}{by_name}{paired}"
    # An uncounted set alone reads like damage, so the complete ones are counted beside it.
    shown = shard_sets if uncounted else lacking
    states = [shard_set.state for shard_set in shown]
    counts = [f"{states.count(state)} {word}" for state, word in _STATE_WORDS if state in states]
    noun = "shard set" if len(shown) == 1 else "shard sets"
    partial = [shard_set for shard_set in lacking if shard_set.state == "partial"]
    named = sum(1 for shard_set in partial if naming_of(index, home, shard_set).pairings)
    mark = f" ({named} paired)" if named else ""
    return f" · {', '.join(counts)} {noun}{mark}"


def set_lines(
    shard_sets: Sequence[ShardSet], index: PairingIndex | None, home: str
) -> list[tuple[str, str | None]]:
    """Each set's line, complete ones included, and its pairing's note (``show``).

    Args:
        shard_sets: The sets of ``home``.
        index: The archive's pairings, or None when they could not be read.
        home: The model id, or ``@NAMESPACE/NAME/v<N>``.

    Returns:
        One pair per set. The second is ``note: <text>`` for a partial set
        whose line names a pairing that has a note, else None.
    """
    lines: list[tuple[str, str | None]] = []
    for shard_set in shard_sets:
        naming = naming_of(index, home, shard_set)
        line = _set_line(shard_set) + _naming_text(shard_set, naming)
        note = None
        if shard_set.state == "partial" and naming.pairings:
            note = note_of(naming.pairings[0])
        if note is not None:
            note = clean_text(f"note: {redact_login(note)}", single_line=True)
        lines.append((line, note))
    return lines


def advisory_lines(
    shard_sets: Sequence[ShardSet], index: PairingIndex | None, home: str
) -> list[str]:
    """One indented ``advisory:`` line per set worth a look (``verify``).

    That is a partial or unrecognized set, and a complete one whose file
    names contradict its count. The arguments are :func:`set_lines`'s.
    """
    return [
        f"  advisory: {_set_line(shard_set)}"
        f"{_naming_text(shard_set, naming_of(index, home, shard_set))}"
        for shard_set in shard_sets
        if shard_set.state != "complete" or shard_set.names_disagree
    ]


def partly_paired_lines(sets: Sequence[PartlyPairedSet]) -> list[str]:
    """One unindented ``advisory:`` line per set a pairing names only in part.

    It says which shards are not named and whether each is archived, never
    whether leaving them out was meant.
    """
    return [_partly_paired_line(partly) for partly in sets]


def _partly_paired_line(partly: PartlyPairedSet) -> str:
    where = f"{partly.model_id}/{partly.name}"
    if partly.required is None:
        noun = "shard" if partly.named == 1 else "shards"
        line = f"names {partly.named} {noun} of {where}, a set the tool cannot count"
    else:
        line = f"names {partly.named} of {partly.required} shards of {where}"
    groups = [
        f"{_listed(paths)} ({word})"
        for word, archived in (("archived", True), ("not archived", False))
        if (paths := [shard.path for shard in partly.not_named if shard.archived is archived])
    ]
    return clean_text(f"advisory: {line}; not named: {', '.join(groups)}", single_line=True)


def _set_line(shard_set: ShardSet) -> str:
    if shard_set.source is None:
        return clean_text(f"{shard_set.name}: {_not_counted(shard_set)}", single_line=True)
    count = f"{shard_set.archived}/{shard_set.required}"
    line = f"{shard_set.name}: {count} shards ({_SOURCES[shard_set.source]})"
    if shard_set.missing:
        line += f", missing {_listed(shard_set.missing)}"
    if shard_set.note is not None:
        line += f"; {shard_set.note}"
    return clean_text(line, single_line=True)


def _not_counted(shard_set: ShardSet) -> str:
    """Why an unrecognized set has no count: its note, or else its file format."""
    ext = PurePosixPath(shard_set.name).suffix
    return f"not counted: {shard_set.note or f'{ext} is not a shard format this tool reads'}"


def _naming_text(shard_set: ShardSet, naming: SetNaming) -> str:
    """How a partial set's line ends: the pairing naming it, or where to say why (spec 0043).

    Empty for any other set, and when "no pairing names it" is not certain.
    """
    if shard_set.state != "partial":
        return ""
    if not naming.pairings:
        return _UNNAMED if naming.certain_none else ""
    first, *others = naming.pairings
    more = f" and {len(others)} more" if others else ""
    said = f"; named by pairing {first.model_id}/{first.id}{more}"
    return clean_text(said, single_line=True)


def _listed(paths: Sequence[str]) -> str:
    """Shard numbers with runs collapsed, or the paths when numbers would be ambiguous."""
    shards = [match for match in map(SHARD_RE.match, paths) if match is not None]
    numbers = [number for number in map(shard_number, paths) if number is not None]
    prefixes = {(shard["prefix"], shard["ext"]) for shard in shards}
    one_series = len(numbers) == len(paths) and len(prefixes) == 1
    parts = _ranges(sorted(numbers)) if one_series else list(paths)
    if len(parts) <= _MOST_MISSING:
        return ", ".join(parts)
    noun = "shards" if one_series else "files"
    return f"{len(paths)} {noun}, first {', '.join(parts[:_MOST_MISSING])}"


def _ranges(numbers: Sequence[int]) -> list[str]:
    """``[1, 2, 3, 5]`` as ``["1-3", "5"]``."""
    runs: list[list[int]] = []
    for number in numbers:
        if runs and number == runs[-1][-1] + 1:
            runs[-1].append(number)
        else:
            runs.append([number])
    return [str(run[0]) if len(run) == 1 else f"{run[0]}-{run[-1]}" for run in runs]
