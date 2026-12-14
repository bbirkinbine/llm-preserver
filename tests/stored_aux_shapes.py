"""A stored auxiliary input laid into an admitted version by hand (spec 0038 criterion 2).

``admit --store-aux`` copies an auxiliary input to
``v<N>/recipe/auxiliary/<name>``, locks it ``a-w`` like an output, and records
it in the recipe's ``aux`` list with ``stored: true``, its SHA-256 and
its size. The ``verify``, ``show`` and ``remove`` tests need such a
version whatever ``admit`` does, so :func:`lay_stored_aux` builds one
from a version ``admit`` already wrote: the copy, then the recipe
rewritten consistently (the record's ``recipe_sha256`` and the manifest
follow, through ``produced_shapes.rewrite_recipe``). What ``admit``
itself writes is pinned in ``test_admit_store_aux.py``.
"""

import hashlib
from pathlib import Path

from produced_shapes import read_recipe, rewrite_recipe

STORED_NAME = "calibration.txt"
STORED = b"calibration text the imatrix was computed from, spec 0038\n" * 40
"""2.3 KiB: big enough that counting it changes a ``human_size`` total."""


def stored_rel(name: str = STORED_NAME) -> str:
    """``recipe/auxiliary/<name>``: a stored aux input's path inside the version."""
    return f"recipe/auxiliary/{name}"


def stored_aux_listing(name: str, content: bytes) -> dict[str, object]:
    """One ``stored_aux`` entry of ``admit``'s result: ``{name, path, size, sha256}``."""
    return {
        "name": name,
        "path": stored_rel(name),
        "size": len(content),
        "sha256": hashlib.sha256(content).hexdigest(),
    }


def lay_stored_aux(version_dir: Path, name: str = STORED_NAME, content: bytes = STORED) -> Path:
    """Store ``content`` as aux input ``name`` of an admitted version; return the copy.

    The recipe's existing ``aux`` entries are kept; one ``stored: true``
    entry is added.
    """
    copy = version_dir / stored_rel(name)
    copy.parent.mkdir(parents=True, exist_ok=True)
    copy.write_bytes(content)
    copy.chmod(copy.stat().st_mode & ~0o222)
    entry = {
        "name": name,
        "sha256": hashlib.sha256(content).hexdigest(),
        "size": len(content),
        "stored": True,
    }
    aux = [*read_recipe(version_dir)["aux"], entry]
    rewrite_recipe(version_dir, aux=sorted(aux, key=lambda item: str(item["name"])))
    return copy
