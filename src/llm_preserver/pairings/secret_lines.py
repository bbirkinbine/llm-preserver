"""Logical lines for the secret scan (spec 0033 criterion 5).

The scan reads text as a shell would see it, so a value split by shell
syntax is still seen whole: backslash-newline continuations are joined
into one logical line, and quoting is removed (``'hf_'"abc"`` reads as
``hf_abc``). Each :class:`LogicalLine` maps a position in its unquoted
text back to the physical line it came from, so a finding still names
the line a human sees.
"""

import re
from bisect import bisect_right
from collections.abc import Iterator
from dataclasses import dataclass

_PIECE = re.compile(r"'([^']*)'?|\"((?:[^\"\\]|\\.)*)\"?|([^'\"]+)", re.DOTALL)


@dataclass(frozen=True)
class LogicalLine:
    """One logical line: continuations joined and quoting removed.

    Attributes:
        text: The unquoted text.
        piece_out: Each kept piece's offset in ``text``.
        piece_in: The same piece's offset in the joined (still quoted) text.
        line_starts: The joined-text offset where each physical line begins.
        first_line: The 1-based physical line the logical line starts on.
    """

    text: str
    piece_out: list[int]
    piece_in: list[int]
    line_starts: list[int]
    first_line: int

    def line_at(self, position: int) -> int:
        """The 1-based physical line of ``text[position]``."""
        index = max(bisect_right(self.piece_out, position) - 1, 0)
        joined = self.piece_in[index] + (position - self.piece_out[index])
        return self.first_line + max(bisect_right(self.line_starts, joined) - 1, 0)


def logical_lines(text: str) -> Iterator[LogicalLine]:
    """Join backslash-newline continuations, then remove quoting, line by line."""
    pieces: list[str] = []
    line_starts: list[int] = []
    first_line = 1
    length = 0
    for number, physical in enumerate(text.split("\n"), start=1):
        raw = physical.removesuffix("\r")
        continued = (len(raw) - len(raw.rstrip("\\"))) % 2 == 1
        line_starts.append(length)
        piece = raw[:-1] if continued else raw
        pieces.append(piece)
        length += len(piece)
        if continued:
            continue
        yield _unquote("".join(pieces), line_starts, first_line)
        pieces, line_starts, length, first_line = [], [], 0, number + 1
    if pieces:  # the text ended on a continuation
        yield _unquote("".join(pieces), line_starts, first_line)


def _unquote(joined: str, line_starts: list[int], first_line: int) -> LogicalLine:
    if "'" not in joined and '"' not in joined:
        return LogicalLine(joined, [0], [0], line_starts, first_line)
    kept: list[str] = []
    piece_out: list[int] = []
    piece_in: list[int] = []
    length = 0
    for match in _PIECE.finditer(joined):
        group = next(index for index in (1, 2, 3) if match.group(index) is not None)
        piece_out.append(length)
        piece_in.append(match.start(group))
        kept.append(match.group(group))
        length += len(kept[-1])
    return LogicalLine("".join(kept), piece_out or [0], piece_in or [0], line_starts, first_line)
