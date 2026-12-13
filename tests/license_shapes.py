"""License files on a hub input, and license copies in a version (spec 0038 criteria 3, 13).

:func:`licensed_shelf` is ``produced_shapes.produced_shelf`` with
``acme/tiny-chat`` (the model every default ``admit`` request reads)
re-laid so its record holds license material beside the weights:

* in the ``gguf`` artifact: ``gguf/LICENSE`` (current, after a
  ``pull --replace`` moved the first copy aside to
  ``gguf/LICENSE.superseded-<date>``, whose stem is still ``license``),
  ``gguf/NOTICE.md``, ``gguf/USE_POLICY.md``, and a ``gguf/README.md``;
* in a second ``hf-snapshot`` artifact: ``hf-snapshot/LICENSE`` and a
  ``hf-snapshot/config.json``.

``admit`` copies exactly :data:`COPIED` (every current record file with
a license stem, from every artifact) to
``recipe/licenses/acme--tiny-chat/<record path>``; the superseded copy,
the README, the config and the weights stay behind.

:func:`lay_license_copy` lays a license copy into a version ``admit``
already wrote, for the ``verify``, ``show`` and ``remove`` tests: the
copy (locked ``a-w``), then one ``license_files`` entry in a
consistently rewritten recipe (``produced_shapes.rewrite_recipe``).
What ``admit`` itself writes is pinned in ``test_admit_license_*.py``.
"""

import hashlib
import json
from pathlib import Path

from migrate_shapes import Q4, Q4_REL, build_directory
from pairing_shapes import MMPROJ, MMPROJ_REL, MODEL_ID, NESTED, NESTED_REL, Shelf, supersede
from produced_shapes import produced_shelf, read_recipe, rewrite_recipe

FIRST_LICENSE = b"Apache License, Version 2.0 (as first pulled)\n" * 30
LICENSE_REL = "gguf/LICENSE"
NOTICE_REL = "gguf/NOTICE.md"
USE_POLICY_REL = "gguf/USE_POLICY.md"
SNAPSHOT_LICENSE_REL = "hf-snapshot/LICENSE"

COPIED: dict[str, bytes] = {
    LICENSE_REL: b"Apache License, Version 2.0 (as re-pulled)\n" * 30,
    NOTICE_REL: b"# NOTICE\n\nThis product includes software from acme.\n" * 4,
    USE_POLICY_REL: b"# Acceptable Use Policy\n\nDo not misuse the model.\n" * 4,
    SNAPSHOT_LICENSE_REL: b"Apache License, Version 2.0 (snapshot copy)\n" * 30,
}
"""Every record path ``admit`` copies from ``acme/tiny-chat``, with its current bytes."""

README_REL = "gguf/README.md"
SNAPSHOT_CONFIG_REL = "hf-snapshot/config.json"


def license_dest(rel: str, model_id: str = MODEL_ID) -> str:
    """``recipe/licenses/<owner>--<repo>/<rel>``: where a direct license copy lands."""
    owner, _, repo = model_id.partition("/")
    return f"recipe/licenses/{owner}--{repo}/{rel}"


def collision_dest(rel: str, content: bytes, model_id: str = MODEL_ID) -> str:
    """``recipe/licenses/<owner>--<repo>/<sha256 first 12 hex>/<rel>``: a colliding copy."""
    owner, _, repo = model_id.partition("/")
    return f"recipe/licenses/{owner}--{repo}/{hashlib.sha256(content).hexdigest()[:12]}/{rel}"


def licensed_shelf(tmp_path: Path) -> Shelf:
    """The produced shelf with license files in ``acme/tiny-chat``'s record (module docstring)."""
    arch = produced_shelf(tmp_path)
    build_directory(
        arch.root,
        MODEL_ID,
        [
            (
                "gguf",
                MODEL_ID,
                {
                    Q4_REL: Q4,
                    MMPROJ_REL: MMPROJ,
                    NESTED_REL: NESTED,
                    LICENSE_REL: FIRST_LICENSE,
                    NOTICE_REL: COPIED[NOTICE_REL],
                    USE_POLICY_REL: COPIED[USE_POLICY_REL],
                    README_REL: b"# tiny-chat\n\nA model card, not a license.\n",
                },
            ),
            (
                "hf-snapshot",
                MODEL_ID,
                {
                    SNAPSHOT_LICENSE_REL: COPIED[SNAPSHOT_LICENSE_REL],
                    SNAPSHOT_CONFIG_REL: b'{"model_type": "tiny"}\n',
                },
            ),
        ],
    )
    supersede(arch.root, MODEL_ID, LICENSE_REL, COPIED[LICENSE_REL])
    return arch


def hub_file(root: Path, rel: str, model_id: str = MODEL_ID) -> Path:
    """An archived file of hub model ``model_id``."""
    return root / "models" / model_id / rel


def repull(root: Path, rel: str, content: bytes, model_id: str = MODEL_ID) -> None:
    """Rewrite one archived hub file and its record entry, as a later re-pull leaves them."""
    hub_file(root, rel, model_id).write_bytes(content)
    path = root / "models" / model_id / "model-record.json"
    record = json.loads(path.read_text(encoding="utf-8"))
    for artifact in record["artifacts"]:
        for entry in artifact["files"]:
            if entry["path"] == rel:
                entry.update(sha256=hashlib.sha256(content).hexdigest(), size=len(content))
    path.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")


def copied_paths(version_dir: Path) -> list[str]:
    """Every file under the version's ``recipe/licenses/``, relative to the version, sorted."""
    base = version_dir / "recipe" / "licenses"
    if not base.is_dir():
        return []
    return sorted(p.relative_to(version_dir).as_posix() for p in base.rglob("*") if p.is_file())


def license_entry(
    rel: str, content: bytes, stored_as: str, via: str | None = None, model_id: str = MODEL_ID
) -> dict[str, object]:
    """One recipe ``license_files`` entry, as ``admit`` writes it."""
    return {
        "model_id": model_id,
        "source_path": rel,
        "stored_as": stored_as,
        "sha256": hashlib.sha256(content).hexdigest(),
        "size": len(content),
        "via": via,
    }


def copied_entries() -> list[dict[str, object]]:
    """The ``license_files`` entries for :data:`COPIED`, sorted by ``stored_as``."""
    entries = [license_entry(rel, content, license_dest(rel)) for rel, content in COPIED.items()]
    return sorted(entries, key=lambda e: str(e["stored_as"]))


def lay_license_copy(
    version_dir: Path,
    rel: str = LICENSE_REL,
    content: bytes = COPIED[LICENSE_REL],
    via: str | None = None,
) -> str:
    """Lay a license copy of ``acme/tiny-chat``'s ``rel`` into an admitted version.

    The copy goes to :func:`license_dest` (locked ``a-w``) and one entry
    joins the recipe's ``license_files``. Returns its ``stored_as``.
    """
    stored_as = license_dest(rel)
    copy = version_dir / stored_as
    copy.parent.mkdir(parents=True, exist_ok=True)
    copy.write_bytes(content)
    copy.chmod(copy.stat().st_mode & ~0o222)
    entries = [*read_recipe(version_dir).get("license_files", [])]
    entries.append(license_entry(rel, content, stored_as, via))
    rewrite_recipe(version_dir, license_files=sorted(entries, key=lambda e: str(e["stored_as"])))
    return stored_as
