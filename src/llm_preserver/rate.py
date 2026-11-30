"""Parse and resolve the ``pull --max-rate`` download cap (spec 0028).

A rate is a positive decimal number with exactly one ``K``, ``M``, or
``G`` suffix (either case), read as KiB/MiB/GiB per second: bytes, not
bits, in the binary units ``human_size`` prints. Arithmetic is exact
(:class:`fractions.Fraction`), so a long fraction rounds the way it
reads rather than the way a float happens to.

The same value can come from ``--max-rate`` or from
``LLM_PRESERVER_MAX_RATE``. The flag wins, an empty variable counts as
unset, and every refusal names the source it came from, so a typo in a
cron environment is not silently ignored.

A cap below :data:`MIN_BYTES_PER_SECOND` (``64K``) is refused when the
source is resolved: below it the pauses between reads grow long enough
for a server to drop the connection mid-file. :func:`parse_rate` alone
still accepts anything that floors to at least 1 B/s.
"""

import re
from dataclasses import dataclass
from fractions import Fraction
from typing import Literal

FLAG_NAME: Literal["--max-rate"] = "--max-rate"
ENV_NAME: Literal["LLM_PRESERVER_MAX_RATE"] = "LLM_PRESERVER_MAX_RATE"

RateSource = Literal["--max-rate", "LLM_PRESERVER_MAX_RATE"]

MIN_BYTES_PER_SECOND = 64 * 1024
MIN_RATE_TEXT = "64K"

_RATE_RE = re.compile(r"([0-9]+(?:\.[0-9]+)?)([KMG])", re.ASCII | re.IGNORECASE)
_MULTIPLIER = {"K": 1024, "M": 1024**2, "G": 1024**3}

# Far past any real link speed, and far below Python's int-string
# conversion limit, so an absurd value is a clean refusal, never a
# traceback from the parser.
_MAX_NUMBER_CHARS = 40

_ACCEPTED_FORMS = (
    "expected a positive number with a K, M, or G suffix "
    "(KiB/s, MiB/s, GiB/s; bytes, not bits), e.g. 20M or 1.5G"
)


class RateError(ValueError):
    """A ``--max-rate`` or ``LLM_PRESERVER_MAX_RATE`` value was refused."""


@dataclass(frozen=True)
class MaxRate:
    """A parsed download cap.

    Attributes:
        bytes_per_second: The cap, rounded down to whole bytes, at least 1.
        text: The canonical form for composed commands: the number as
            typed with the suffix uppercased (``1.5g`` -> ``1.5G``).
    """

    bytes_per_second: int
    text: str


def parse_rate(text: str) -> MaxRate:
    """Parse one rate value.

    Args:
        text: The value as given; surrounding whitespace is ignored.

    Returns:
        The parsed cap.

    Raises:
        RateError: The value is not a positive number with one K/M/G
            suffix, or rounds down to less than one byte per second.
    """
    stripped = text.strip()
    match = _RATE_RE.fullmatch(stripped)
    if match is None or len(match.group(1)) > _MAX_NUMBER_CHARS:
        raise RateError(f"invalid rate {stripped!r}: {_ACCEPTED_FORMS}")
    number, suffix = match.group(1), match.group(2).upper()
    bytes_per_second = int(Fraction(number) * _MULTIPLIER[suffix])
    if bytes_per_second < 1:
        raise RateError(f"invalid rate {stripped!r}: below 1 byte per second; {_ACCEPTED_FORMS}")
    return MaxRate(bytes_per_second=bytes_per_second, text=f"{number}{suffix}")


def resolve_max_rate(flag: str | None, env_value: str | None) -> tuple[MaxRate, RateSource] | None:
    """Pick the cap in effect from the flag and the environment.

    Args:
        flag: The ``--max-rate`` value, or None when the flag was not given.
        env_value: The ``LLM_PRESERVER_MAX_RATE`` value, or None when unset.

    Returns:
        The cap and the name of its source, or None when neither source
        sets one. A given flag wins, and the environment is then not
        read at all; an empty or whitespace-only variable is unset.

    Raises:
        RateError: The value in effect is invalid or below ``64K``; the
            message names its source.
    """
    if flag is not None:
        return _from_source(flag, FLAG_NAME), FLAG_NAME
    if env_value is None or not env_value.strip():
        return None
    return _from_source(env_value, ENV_NAME), ENV_NAME


def _from_source(value: str, source: RateSource) -> MaxRate:
    try:
        rate = parse_rate(value)
    except RateError as exc:
        raise RateError(f"{source}: {exc}") from None
    if rate.bytes_per_second < MIN_BYTES_PER_SECOND:
        raise RateError(
            f"{source}: rate {value.strip()!r} is below the minimum of {MIN_RATE_TEXT} "
            "(64 KiB/s): slower reads pause long enough for a server to drop the "
            "connection mid-file"
        )
    return rate
