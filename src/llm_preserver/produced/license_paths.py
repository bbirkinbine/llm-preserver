"""Where each license copy goes: de-duplication and collisions (spec 0038 criteria 3, 13).

Candidates sort by (direct before carried, ``model_id``,
``source_path``, ``sha256``, ``via``). The first for a destination
takes it; a later one with the same SHA-256 shares it (one file, its
own entry); one with a different SHA-256 goes to
``recipe/licenses/<owner>--<repo>/<sha256 first 12 hex>/<record path>``,
so no terms are dropped. One entry per distinct (``model_id``,
``source_path``, ``stored_as``, ``sha256``, ``via``); each
``stored_as`` is written once.
"""

from dataclasses import dataclass
from pathlib import Path

from .recipe import LICENSES_DIRNAME, RECIPE_DIRNAME, RecipeLicenseFile
from .recipe_checks import StoredSource

_SHA_PREFIX_HEX = 12


@dataclass(frozen=True)
class Candidate:
    """One license file an input carries, checked and hashed.

    Attributes:
        carried: True when it comes through a produced input.
        model_id: The hub model whose license file it is.
        source_path: Its path in that model's record.
        sha256: Its SHA-256, as hashed from ``local``.
        size: Its size in bytes.
        via: The produced input it comes through (``@NS/NAME/v<N>``);
            None for a direct one.
        wanted: The ``stored_as`` it asks for.
        local: The archived file to copy.
        label: How a problem names it.
    """

    carried: bool
    model_id: str
    source_path: str
    sha256: str
    size: int
    via: str | None
    wanted: str
    local: Path
    label: str


def resolve_copies(
    candidates: list[Candidate],
) -> tuple[list[RecipeLicenseFile], list[StoredSource]]:
    """Give each candidate its ``stored_as`` (module docstring).

    Returns:
        The recipe's ``license_files`` entries, and the files to copy,
        one per ``stored_as``.
    """
    taken: dict[str, str] = {}
    entries: dict[tuple[str, str, str, str, str | None], RecipeLicenseFile] = {}
    sources: list[StoredSource] = []
    for item in sorted(candidates, key=_order):
        dest = item.wanted
        if taken.get(dest, item.sha256) != item.sha256:
            dest = _collision_dest(item, item.sha256[:_SHA_PREFIX_HEX])
        if taken.get(dest, item.sha256) != item.sha256:
            dest = _collision_dest(item, item.sha256)  # a 12-hex prefix shared by two files
        if dest not in taken:
            taken[dest] = item.sha256
            sources.append(StoredSource(item.label, item.local, dest, item.sha256, item.size))
        key = (item.model_id, item.source_path, dest, item.sha256, item.via)
        entries.setdefault(
            key,
            RecipeLicenseFile(
                model_id=item.model_id,
                source_path=item.source_path,
                stored_as=dest,
                sha256=item.sha256,
                size=item.size,
                via=item.via,
            ),
        )
    return list(entries.values()), sources


def _order(item: Candidate) -> tuple[bool, str, str, str, str]:
    return (item.carried, item.model_id, item.source_path, item.sha256, item.via or "")


def _collision_dest(item: Candidate, prefix: str) -> str:
    """``recipe/licenses/<owner>--<repo>/<prefix>/<record path>``."""
    owner, _, repo = item.model_id.partition("/")
    return f"{RECIPE_DIRNAME}/{LICENSES_DIRNAME}/{owner}--{repo}/{prefix}/{item.source_path}"
