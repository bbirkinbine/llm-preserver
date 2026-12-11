"""A pairing's test state, derived from its ``tests/`` (spec 0035 criterion 11).

State is never stored (ADR 0004 rule 12): :func:`read_history` reads
the pairing's result files on every call. A pairing with any readable
``pass`` result is ``proven``; otherwise it is ``recorded``. The latest
result is the one with the newest ``started_at``, compared as an
instant; a tie goes to the later-written file, by collision number
(the plain name is 1, ``-N`` is N). A later failure does not undo
``proven``, and it is still the latest (ADR 0004 rule 9).

A result file that cannot be read, or that needs a newer reader than
this tool, counts toward nothing and is listed by name in
``unreadable``, never treated as a failure. Dot entries (the store's
``.tmp-*`` temporary file, editor or OS litter) are neither counted
nor listed.
Reading never creates ``tests/``.
"""

import logging
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from .result_file import RESULTS_DIRNAME, PairTestResult, ResultReadError, load_result

logger = logging.getLogger(__name__)

_COLLISION = re.compile(r"-(?P<number>[0-9]+)\.json$")
"""The ``-N`` suffix the store adds on a same-second collision."""


@dataclass(frozen=True)
class LatestResult:
    """The newest readable result of a pairing.

    Attributes:
        file: The result's file name inside ``tests/``.
        result: The parsed result.
    """

    file: str
    result: PairTestResult


@dataclass(frozen=True)
class ResultHistory:
    """What a pairing's ``tests/`` holds, as far as this tool can read it.

    Attributes:
        count: How many result files could be read.
        latest: The newest readable result, or None when there is none.
        unreadable: Names of result files that could not be read or
            need a newer reader, sorted; they count toward nothing.
        proven: True when any readable result is a ``pass``.
    """

    count: int = 0
    latest: LatestResult | None = None
    unreadable: tuple[str, ...] = field(default_factory=tuple)
    proven: bool = False

    @property
    def state(self) -> str:
        """``proven`` or ``recorded``."""
        return "proven" if self.proven else "recorded"

    @property
    def latest_failed(self) -> bool:
        """True when the latest readable result is not a pass (a timeout included)."""
        return self.latest is not None and self.latest.result.outcome != "pass"


EMPTY_HISTORY = ResultHistory()
"""The history of a pairing with no result this tool could see."""


def read_history(pairing_dir: Path) -> ResultHistory:
    """Read every result file under ``<pairing_dir>/tests/``; never writes.

    Args:
        pairing_dir: The pairing's directory.

    Returns:
        The derived history. A pairing without ``tests/`` has the empty
        history. A ``tests`` that is a symlink (never followed) or that
        cannot be listed is reported as one unreadable entry, ``tests``.
    """
    tests = pairing_dir / RESULTS_DIRNAME
    if tests.is_symlink():
        logger.debug("not following symlinked %s", tests)
        return ResultHistory(unreadable=(RESULTS_DIRNAME,))
    if not tests.is_dir():
        return EMPTY_HISTORY
    try:
        names = sorted(entry.name for entry in tests.iterdir())
    except OSError as exc:
        logger.debug("cannot list %s: %s", tests, exc)
        return ResultHistory(unreadable=(RESULTS_DIRNAME,))
    readable: list[LatestResult] = []
    unreadable: list[str] = []
    for name in names:
        if name.startswith("."):
            continue
        try:
            readable.append(LatestResult(name, load_result(tests / name)))
        except ResultReadError as exc:
            logger.debug("test result counts toward nothing: %s", exc)
            unreadable.append(name)
    latest = max(readable, key=_recency, default=None)
    return ResultHistory(
        count=len(readable),
        latest=latest,
        unreadable=tuple(unreadable),
        proven=any(entry.result.outcome == "pass" for entry in readable),
    )


def _recency(entry: LatestResult) -> tuple[datetime, int, str]:
    """Sort key: start instant, then collision number, then name."""
    started = entry.result.started_at
    if started.tzinfo is None:
        started = started.replace(tzinfo=UTC)
    found = _COLLISION.search(entry.file)
    number = int(found.group("number")) if found else 1
    return (started, number, entry.file)
