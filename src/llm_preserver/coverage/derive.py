"""From a model record to its shard sets (spec 0041 criteria 1-5).

A safetensors index comes first, since it names its shards exactly. The
remaining shard-shaped names are grouped by folder, prefix and extension
(and, for GGUF, by total: two totals are two splits, D6), and counted by
one GGUF header's ``split.count`` or, failing that, by the total in the
names. "Archived" means named by the record: a recorded shard
that is gone from disk is ``verify``'s finding, not a coverage gap.
"""

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from llm_preserver.coverage.gguf_header import read_split_count
from llm_preserver.coverage.models import MAX_SHARDS, MetadataError, ShardSet
from llm_preserver.coverage.safetensors_index import INDEX_SUFFIX, read_required_files
from llm_preserver.path_safety import escapes_model_dir
from llm_preserver.records import ModelRecord
from llm_preserver.shard_sets import SHARD_RE

_GGUF = ".gguf"
_SAFETENSORS = ".safetensors"


@dataclass(frozen=True)
class _Shard:
    """One shard-shaped file name; the number and total keep their padding."""

    path: str
    stem: str  # the folder and prefix: everything before "-<number>-of-"
    number: str
    total: str
    ext: str

    @property
    def set_name(self) -> str:
        return f"{self.stem}-*{self.ext}"


def shard_sets_of(record: ModelRecord, model_dir: Path) -> list[ShardSet]:
    """Every sharded weight set ``record`` names, and what each one lacks.

    Offline and read-only: at most one metadata read per set. Superseded
    copies are ignored.

    Args:
        record: The model's record.
        model_dir: The directory the record's paths are relative to.

    Returns:
        The sets, sorted by name. Metadata that cannot be used falls back
        to the file names with a ``note``; it never raises.
    """
    live = {
        entry.path
        for artifact in record.artifacts
        for entry in artifact.files
        if not entry.is_superseded
    }
    found: list[ShardSet] = []
    in_an_index: set[str] = set()
    bad_indexes: dict[str, list[str]] = defaultdict(list)
    for index in sorted(path for path in live if path.endswith(INDEX_SUFFIX)):
        folder = PurePosixPath(index).parent
        try:
            names = read_required_files(_payload(model_dir, index))
        except MetadataError as exc:
            bad_indexes[str(folder)].append(f"{PurePosixPath(index).name} not used: {exc}")
            continue
        required = {str(folder / name) for name in names}
        in_an_index |= required
        if required & live:
            found.append(_from_index(index, required, live))
    groups: dict[str, dict[int, list[_Shard]]] = defaultdict(lambda: defaultdict(list))
    for path in sorted(live - in_an_index):
        shard = _parse(path)
        if shard is not None:
            split = _whole(shard.total) if shard.ext == _GGUF else 0
            groups[shard.set_name][split].append(shard)
    for name, splits in groups.items():
        for shards in splits.values():
            one = shards[0]
            own_name = name if len(splits) == 1 else f"{one.stem}-*-of-{one.total}{one.ext}"
            folder_notes = bad_indexes.get(str(PurePosixPath(one.path).parent), [])
            found.append(_from_names(own_name, shards, model_dir, folder_notes))
    return sorted(found, key=lambda shard_set: shard_set.name)


def _from_index(index: str, required: set[str], live: set[str]) -> ShardSet:
    missing = tuple(sorted(required - live))
    return ShardSet(
        name=index,
        state="partial" if missing else "complete",
        source="safetensors-index",
        required=len(required),
        archived=len(required) - len(missing),
        missing=missing,
        held=tuple((path,) for path in sorted(required & live)),
    )


def _from_names(
    name: str, shards: list[_Shard], model_dir: Path, bad_indexes: list[str]
) -> ShardSet:
    """The set ``shards`` belong to, counted by a GGUF header or by their names."""
    carried: dict[int, list[str]] = defaultdict(list)
    for shard in shards:
        carried[_whole(shard.number)].append(shard.path)
    numbers = carried.keys()
    every = tuple(tuple(sorted(carried[number])) for number in sorted(numbers))
    ext = shards[0].ext
    if ext not in (_GGUF, _SAFETENSORS):
        return ShardSet(name, "unrecognized", None, None, len(numbers), held=every)
    notes = list(bad_indexes) if ext == _SAFETENSORS else []
    totals = sorted({_whole(shard.total) for shard in shards})
    split_count: int | None = None
    if ext == _GGUF:
        try:
            split_count = _split_count(shards, model_dir)
        except MetadataError as exc:
            notes.append(f"split.count not used: {exc}")
    if len(totals) > 1:
        notes.append(f"the file names disagree on the total: {_listed(totals)}")
    elif split_count is not None and split_count != totals[0]:
        notes.append(f"the file names say {_shown(totals[0])}")
    required = totals[-1] if split_count is None else split_count
    if not 0 < required <= MAX_SHARDS:
        notes.append(f"a total of {_shown(required)} is not believable")
        return ShardSet(
            name, "unrecognized", None, None, len(numbers), note="; ".join(notes), held=every
        )
    first = 0 if 0 in numbers else 1
    needed = range(first, first + required)
    past_the_total = any(number not in needed for number in numbers)
    if past_the_total:
        notes.append(f"some shard numbers are outside {needed[0]}-{needed[-1]}")
    absent = [number for number in needed if number not in numbers]
    return ShardSet(
        name=name,
        state="partial" if absent else "complete",
        source="filename" if split_count is None else "gguf-split-count",
        required=required,
        archived=required - len(absent),
        missing=_names_of(absent, required, shards),
        names_disagree=past_the_total or totals != [required],
        note="; ".join(notes) or None,
        held=tuple(tuple(sorted(carried[number])) for number in needed if number in numbers),
    )


def _split_count(shards: list[_Shard], model_dir: Path) -> int:
    """``split.count`` from one shard, not the first when another can be read.

    The first shard holds the key after the whole tokenizer, the others in
    their first bytes. Only one is read: a set whose preferred shard is
    damaged is ``verify``'s business.

    Raises:
        MetadataError: No shard is on disk to read, or its header cannot
            be used.
    """
    by_preference = sorted(shards, key=lambda s: (_whole(s.number) <= 1, _whole(s.number), s.path))
    for shard in by_preference:
        try:
            path = _payload(model_dir, shard.path)
        except MetadataError:
            continue
        count = read_split_count(path)
        if count is None:
            raise MetadataError("the GGUF header gives no count")
        return count
    raise MetadataError("no shard could be read from disk")


def _payload(model_dir: Path, rel_path: str) -> Path:
    """``rel_path`` as a real file inside ``model_dir``; never through a symlink."""
    path = model_dir / rel_path
    try:
        usable = not escapes_model_dir(model_dir, rel_path) and path.is_file()
    except (OSError, ValueError):  # a name this filesystem cannot hold
        usable = False
    if not usable:
        raise MetadataError("it is not a file inside the model directory")
    return path


def _parse(path: str) -> _Shard | None:
    pure = PurePosixPath(path)
    match = SHARD_RE.match(pure.name)
    if match is None:
        return None
    stem = str(pure.parent / match["prefix"])
    return _Shard(path, stem, match["index"], match["total"], match["ext"])


def _names_of(numbers: Iterable[int], required: int, shards: list[_Shard]) -> tuple[str, ...]:
    """The paths the shards ``numbers`` would have, padded as the archived ones are."""
    like = max(shards, key=lambda shard: _whole(shard.total))
    total = str(required).zfill(len(like.total))
    width = len(like.number)
    return tuple(f"{like.stem}-{number:0{width}d}-of-{total}{like.ext}" for number in numbers)


def _whole(digits: str) -> int:
    """``digits`` as a number, capped just over :data:`MAX_SHARDS`.

    A record's paths are untrusted, and ``int`` refuses very long digit
    strings.
    """
    significant = digits.lstrip("0")
    over = MAX_SHARDS + 1
    return over if len(significant) > len(str(over)) else min(int(significant or "0"), over)


def _shown(total: int) -> str:
    return f"over {MAX_SHARDS}" if total > MAX_SHARDS else str(total)


def _listed(totals: list[int]) -> str:
    """Up to five totals, since one set can disagree with itself many ways."""
    shown = ", ".join(_shown(total) for total in totals[-5:])
    return shown if len(totals) <= 5 else f"{shown} and others"
