"""Whether a pairing's pinned commits hold their whole submodule closure (spec 0033 8).

Derived from the pin records in ``sources.json``, never stored: each
engine or dependency commit must have a pin record, that record must
list no unresolved submodule links, and every submodule link it names
must in turn have its own complete pin record (spec 0031 stores each
repo's direct links only, so the closure is followed link by link).

A recorded URL is matched to its ``sources.json`` entry by the URL
itself, then by layout key, so a trailing ``/`` or a differently cased
host still finds the entry.
"""

from llm_preserver.references import Reference
from llm_preserver.sources.add import find_entry
from llm_preserver.sources.errors import SourceUserError
from llm_preserver.sources.models import SourceEntry, SourcePin, SourcesFile
from llm_preserver.sources.urls import UrlPolicy, parse_source_url

_LOOKUP_POLICY = UrlPolicy(allow_file=True)
"""Admits every scheme a declared URL can carry, to compute its layout key.

Used only to match a URL already recorded in the archive to its entry;
nothing is fetched with it.
"""


def source_key(url: str) -> str | None:
    """The layout key ``<host>/<owner>/<repo>`` of a recorded URL, or None.

    None when the URL is not one a source could have been declared with.
    """
    try:
        return parse_source_url(url, _LOOKUP_POLICY).key
    except SourceUserError:
        return None


def same_source(first: str, second: str) -> bool:
    """True when two URLs name the same source repo."""
    if first.rstrip("/") == second.rstrip("/"):
        return True
    key = source_key(first)
    return key is not None and key == source_key(second)


def entry_for(declared: SourcesFile, url: str) -> SourceEntry | None:
    """The declared entry for ``url``, or None when it is not declared."""
    for entry in declared.sources:
        if entry.url.rstrip("/") == url.rstrip("/"):
            return entry
    key = source_key(url)
    return find_entry(declared, key) if key is not None else None


def pin_for(declared: SourcesFile, url: str, sha: str) -> SourcePin | None:
    """The pin record of ``sha`` in ``url``'s entry, or None."""
    entry = entry_for(declared, url)
    if entry is None:
        return None
    return next((pin for pin in entry.pins if pin.sha == sha.lower()), None)


def closure_incomplete(declared: SourcesFile, commits: list[Reference]) -> bool:
    """True when any of ``commits`` lacks a complete pinned submodule closure.

    Args:
        declared: The archive's ``sources.json``.
        commits: The pairing's engine and dependency ``commit`` references.

    Returns:
        True when a commit in the closure has no pin record, or a pin
        record with unresolved submodule links; False otherwise.
    """
    seen: set[tuple[str, str]] = set()
    stack = [(ref.target, ref.pin) for ref in commits]
    while stack:
        url, sha = stack.pop()
        if (url, sha) in seen:
            continue
        seen.add((url, sha))
        pin = pin_for(declared, url, sha)
        if pin is None or pin.unresolved:
            return True
        stack += [(link.target, link.pin) for link in pin.submodules]
    return False
