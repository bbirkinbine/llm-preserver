"""Reading and planting an artifact's acquisition scope (spec 0041, criterion 11).

Plain helpers, no fixtures, like ``produced_shapes.py``. ``scope_of``
reads the typed field, so a record that merely carries the key as an
unknown extra is not mistaken for support. ``plant_scope`` edits the
JSON directly, the way a record written by another run or an older tool
would look.
"""

import json
from pathlib import Path

from llm_preserver.records import RECORD_FILENAME, load_record

Scope = tuple[str, str] | None
"""``(scope, revision)``, or None for unknown."""

COMMIT_A = "a" * 40
COMMIT_B = "b" * 40
WHOLE_A: Scope = ("whole-repo", COMMIT_A)
WHOLE_B: Scope = ("whole-repo", COMMIT_B)
SELECTIVE_A: Scope = ("selective", COMMIT_A)


def scope_json(scope: Scope) -> dict[str, str] | None:
    """The record's JSON shape for ``scope``."""
    return None if scope is None else {"scope": scope[0], "revision": scope[1]}


def scope_of(model_dir: Path, artifact: int = 0) -> Scope:
    """The scope recorded on one artifact of the record in ``model_dir``."""
    recorded = load_record(model_dir).artifacts[artifact].acquisition_scope
    return None if recorded is None else (recorded.scope, recorded.revision)


def edit_record(model_dir: Path, edit) -> None:
    """Apply ``edit`` to the record's parsed JSON and write it back."""
    path = model_dir / RECORD_FILENAME
    data = json.loads(path.read_text(encoding="utf-8"))
    edit(data)
    path.write_text(json.dumps(data), encoding="utf-8")


def plant_scope(model_dir: Path, scope: Scope) -> None:
    """Make artifact 0 carry ``scope``; None removes the key, as before schema 8."""

    def edit(data) -> None:
        data["artifacts"][0].pop("acquisition_scope", None)
        if scope is not None:
            data["artifacts"][0]["acquisition_scope"] = scope_json(scope)

    edit_record(model_dir, edit)
