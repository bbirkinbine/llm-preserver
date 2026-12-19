"""Which shards of a weight set a pairing leaves out (spec 0042 criteria 1-4).

A set is partly paired when a pairing names at least one of its shards and
not all of them. That is a fact about the records, not a fault: an engine
may read the missing part from another repo. Which sets a record has comes
from :mod:`llm_preserver.coverage` (spec 0041). Reads only.
"""

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path

from llm_preserver.archive import PRODUCED_PREFIX
from llm_preserver.coverage import ShardSet, shard_sets_of
from llm_preserver.produced.ids import ProducedId, version_dir
from llm_preserver.produced.index import IndexedVersion, load_version
from llm_preserver.references import parse_file_target, split_produced_version
from llm_preserver.shard_sets import shard_number

from .inputs import RecordBook


@dataclass(frozen=True)
class UnnamedShard:
    """One shard of a set that the pairing does not name.

    Attributes:
        paths: The archived files carrying the shard (normally one), or
            the one path it would have when it is not archived.
        archived: Whether the record names it.
    """

    paths: tuple[str, ...]
    archived: bool

    @property
    def path(self) -> str:
        """The path it is reported by."""
        return self.paths[0]


@dataclass(frozen=True)
class PartlyPairedSet:
    """A shard set a pairing names only in part.

    Attributes:
        model_id: The hub model, or ``@NAMESPACE/NAME/v<N>``.
        name: The set's name, relative to the model directory.
        required: How many shards the set needs; None when it cannot be
            counted.
        named: How many of them the pairing names.
        not_named: The others, in shard order (by path for an index).
    """

    model_id: str
    name: str
    required: int | None
    named: int
    not_named: tuple[UnnamedShard, ...]


@dataclass(frozen=True)
class PartlyPaired:
    """Every partly paired set of one pairing.

    Attributes:
        sets: The sets, by first-named model and then set name.
        unread: A record could not be read, so ``sets`` may lack some.
    """

    sets: list[PartlyPairedSet] = field(default_factory=list)
    unread: bool = False


class ShardSetBook:
    """The shard sets of each model or produced version, derived at most once per run."""

    def __init__(self, root: Path, records: RecordBook | None = None) -> None:
        """Derive sets from the archive at ``root``.

        Args:
            root: The archive root.
            records: The run's hub records, when it already reads them.
        """
        self._root = root
        self._records = RecordBook(root) if records is None else records
        self._sets: dict[str, list[ShardSet] | None] = {}

    def get(self, home: str) -> list[ShardSet] | None:
        """The shard sets of ``home``; None when its record cannot be read.

        Args:
            home: ``<owner>/<repo>`` or ``@NAMESPACE/NAME/v<N>``.
        """
        if home not in self._sets:
            self._sets[home] = self._derive(home)
        return self._sets[home]

    def _derive(self, home: str) -> list[ShardSet] | None:
        if home.startswith(PRODUCED_PREFIX):
            id_text, number = split_produced_version(home)
            produced_id = ProducedId.parse(id_text)
            entry = load_version(produced_id, number, version_dir(self._root, produced_id, number))
            if not isinstance(entry, IndexedVersion):
                return None
            return shard_sets_of(entry.record, entry.path)
        record = self._records.get(home)
        return None if record is None else shard_sets_of(record, self._records.model_dir(home))


def partly_paired_sets(targets: Iterable[str], book: ShardSetBook) -> PartlyPaired:
    """What a pairing naming ``targets`` leaves out, over every model it names files of.

    Args:
        targets: The pairing's ``model-file`` reference targets.
        book: The run's shard sets.
    """
    named: dict[str, list[str]] = defaultdict(list)
    for target in targets:
        home, path = parse_file_target(target)
        named[home].append(path)
    sets: list[PartlyPairedSet] = []
    unread = False
    for home, paths in named.items():
        shard_sets = book.get(home)
        if shard_sets is None:
            unread = True
        else:
            sets += partly_paired_of(home, paths, shard_sets)
    return PartlyPaired(sets, unread)


def partly_paired_of(
    home: str, named: Iterable[str], shard_sets: Iterable[ShardSet]
) -> list[PartlyPairedSet]:
    """The sets of one model or version that a pairing names only in part.

    Args:
        home: ``<owner>/<repo>`` or ``@NAMESPACE/NAME/v<N>``.
        named: The paths the pairing names there, relative to the model
            directory. One the record no longer holds still counts when
            its path is the one the set gives that shard.
        shard_sets: The sets :func:`~llm_preserver.coverage.shard_sets_of`
            derived for it.
    """
    wanted = set(named)
    found: list[PartlyPairedSet] = []
    for shard_set in shard_sets:
        shards = [UnnamedShard(paths, archived=True) for paths in shard_set.held]
        shards += [UnnamedShard((path,), archived=False) for path in shard_set.missing]
        left_out = [shard for shard in shards if wanted.isdisjoint(shard.paths)]
        if not left_out or len(left_out) == len(shards):
            continue
        if shard_set.source == "safetensors-index":
            left_out.sort(key=lambda shard: shard.path)
        elif shard_set.missing:  # merge the two lists, each already in shard order
            left_out.sort(key=lambda shard: shard_number(shard.path) or 0)
        found.append(
            PartlyPairedSet(
                model_id=home,
                name=shard_set.name,
                required=shard_set.required,
                named=len(shards) - len(left_out),
                not_named=tuple(left_out),
            )
        )
    return found
