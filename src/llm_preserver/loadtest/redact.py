"""Redact secret lines from a result's output tails (spec 0035 criterion 8).

An engine's logs can echo a token it was given, and a result file is
kept for good. Before a stdout or stderr tail is written,
:func:`redact_tail` runs ``pair add``'s secret scanner
(:func:`~llm_preserver.pairings.secret_scan.scan_text`) over it and
replaces every flagged physical line with one marker line naming the
kind of secret, never the value. A run of adjacent flagged lines becomes
one marker. Lines the scanner joins into one logical line (a
backslash-newline continuation) are redacted together, since a value
may continue past the line it starts on.

A private-key block is redacted from its ``BEGIN`` line to the matching
``END`` line, or to the end of the tail when the END was not captured.
An ``END ... PRIVATE KEY`` line whose BEGIN fell outside the tail is
redacted with everything before it.

This is the scanner's coverage, not a guarantee: its documented misses
(high-confidence shapes only) apply to engine logs too.
"""

import re

from llm_preserver.pairings.secret_lines import logical_lines
from llm_preserver.pairings.secret_scan import scan_text

MARKER = "[redacted by llm-preserver: {kind}]"
"""The line that replaces a flagged line or run of lines."""

_KEY_KIND = "a private key block"
_KEY_LINE = re.compile(r"-{5}(BEGIN|END)[ A-Z0-9_-]{0,100}PRIVATE[ ]KEY(?:[ ]BLOCK)?-{5}", re.I)


def redact_tail(name: str, text: str) -> str:
    """``text`` with every line the secret scanner flags replaced by a marker.

    Args:
        name: The stream's name (``stdout`` or ``stderr``), for the scanner.
        text: The tail, as decoded.

    Returns:
        ``text`` unchanged when nothing is flagged; otherwise the same
        lines, each flagged run replaced by one :data:`MARKER` line.
    """
    findings = scan_text(name, text)
    lines = text.split("\n")
    flagged: dict[int, str] = {}  # 0-based physical line -> kind
    spans = _logical_spans(text) if findings else {}
    for finding in findings:
        start = finding.line - 1
        if finding.kind == _KEY_KIND:
            span = _key_block(lines, start)
        else:
            span = spans.get(start, range(start, start + 1))
        for index in span:
            flagged.setdefault(index, finding.kind)
    for index in _orphan_key_end(lines):
        flagged.setdefault(index, _KEY_KIND)
    if not flagged:
        return text
    kept: list[str] = []
    for index, line in enumerate(lines):
        if index not in flagged:
            kept.append(line)
        elif index - 1 not in flagged:
            kept.append(MARKER.format(kind=flagged[index]))
    return "\n".join(kept)


def _logical_spans(text: str) -> dict[int, range]:
    """Each 0-based physical line's whole logical line, for continued lines only."""
    spans: dict[int, range] = {}
    for logical in logical_lines(text):
        count = len(logical.line_starts)
        if count > 1:
            first = logical.first_line - 1
            for index in range(first, first + count):
                spans[index] = range(first, first + count)
    return spans


def _key_block(lines: list[str], start: int) -> range:
    """From the BEGIN line at ``start`` to the next END key line, else to the end."""
    for index in range(start + 1, len(lines)):
        match = _KEY_LINE.search(lines[index])
        if match is not None and match.group(1).upper() == "END":
            return range(start, index + 1)
    return range(start, len(lines))


def _orphan_key_end(lines: list[str]) -> range:
    """Lines up to an ``END`` key line seen before any ``BEGIN`` (the tail cut the BEGIN)."""
    for index, line in enumerate(lines):
        match = _KEY_LINE.search(line)
        if match is not None:
            return range(index + 1) if match.group(1).upper() == "END" else range(0)
    return range(0)
