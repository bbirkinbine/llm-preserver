"""How ``status``, ``show`` and ``verify`` word shard coverage (spec 0041 criteria 7-10).

One wording for all three, so a set never reads differently by command.
Index names are hub text no record validator has checked: every line here
is cleaned before it is returned.
"""

from collections.abc import Sequence

from llm_preserver.archive import ModelSummary
from llm_preserver.coverage import ShardSet, shard_sets_of
from llm_preserver.render import clean_text
from llm_preserver.shard_sets import SHARD_RE

_SOURCES = {
    "safetensors-index": "safetensors index",
    "gguf-split-count": "split.count",
    "filename": "filename-derived",
}
_MOST_MISSING = 10
"""How many missing names or number ranges one line spells out."""


def coverage_suffix(summary: ModelSummary) -> str:
    """What ``status`` appends to a model's completeness cell.

    Args:
        summary: The model's inventory summary.

    Returns:
        Empty when every set is complete or there is none, else text
        starting with `` · ``.
    """
    if summary.record is None or summary.model_dir is None:
        return ""
    lacking = [
        shard_set
        for shard_set in shard_sets_of(summary.record, summary.model_dir)
        if shard_set.state != "complete"
    ]
    if not lacking:
        return ""
    if len(lacking) == 1:
        (only,) = lacking
        if only.state == "unrecognized":
            return " · unrecognized shard names"
        by_name = f" {_SOURCES['filename']}" if only.source == "filename" else ""
        return f" · {only.archived}/{only.required}{by_name}"
    states = [shard_set.state for shard_set in lacking]
    counts = [
        f"{states.count(state)} {state}" for state in ("partial", "unrecognized") if state in states
    ]
    return f" · {', '.join(counts)} shard sets"


def set_lines(shard_sets: Sequence[ShardSet]) -> list[str]:
    """One line per set, complete ones included (``show``)."""
    return [_set_line(shard_set) for shard_set in shard_sets]


def advisory_lines(shard_sets: Sequence[ShardSet]) -> list[str]:
    """One indented ``advisory:`` line per set worth a look (``verify``).

    That is a partial or unrecognized set, and a complete one whose file
    names contradict its count.
    """
    return [
        f"  advisory: {_set_line(shard_set)}"
        for shard_set in shard_sets
        if shard_set.state != "complete" or shard_set.names_disagree
    ]


def _set_line(shard_set: ShardSet) -> str:
    if shard_set.source is None:
        line = f"{shard_set.name}: not a recognized shard set"
    else:
        count = f"{shard_set.archived}/{shard_set.required}"
        line = f"{shard_set.name}: {count} shards ({_SOURCES[shard_set.source]})"
        if shard_set.missing:
            line += f", missing {_missing(shard_set.missing)}"
    if shard_set.note is not None:
        line += f"; {shard_set.note}"
    return clean_text(line, single_line=True)


def _missing(paths: Sequence[str]) -> str:
    """Shard numbers with runs collapsed, or the paths when numbers would be ambiguous."""
    shards = [match for match in map(SHARD_RE.match, paths) if match is not None]
    numbers = [int(shard["index"]) for shard in shards]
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
