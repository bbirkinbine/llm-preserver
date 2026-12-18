"""Archive shapes for spec 0032: ``migrate`` and local derivatives.

A local derivative is a model the owner made (an EXL3 quant, a LoRA):
no hub repo published it, so its artifact records ``source_repo: null``
and a hand-written ``local_derivative: true`` that the record schema
keeps under ``extra="allow"``. The live archive's shape (spec 0032
notes): a ``local-private/<name>`` record holding one ``hf-snapshot``
artifact, in its own top-level directory.

Built on ``migrate_shapes.build_directory`` so payload bytes are real
and ``verify`` can hash them.
"""

import json
from pathlib import Path

from migrate_shapes import Q4, Q4_REL, Q8, Q8_REL, RENAME_DIR_ID, build_directory

from llm_preserver.archive import MARKER_FILENAME
from llm_preserver.records import RECORD_FILENAME

LOCAL_ID = "local-private/tiny-chat-exl3"
"""A standalone local derivative's directory and ``hub_id``."""

EXL3_REL = "exl3/model.safetensors"
EXL3 = b"exl3 4.0bpw weight bytes"
EXL3_CONFIG_REL = "exl3/config.json"
EXL3_CONFIG = b'{"quant_method": "exl3"}\n'
DERIVATIVE_PAYLOADS = {EXL3_REL: EXL3, EXL3_CONFIG_REL: EXL3_CONFIG}

FOREIGN_ID = "unsloth/tiny-chat-GGUF"
"""The hub repo whose quant sits beside a derivative in the mixed shape."""

DERIVATIVE_FIELDS: dict[str, object] = {
    "local_derivative": True,
    "conversion_source_repo": "https://huggingface.co/Qwen/tiny-chat",
    "converter_revision": "b" * 40,
    "converter_args": {"bits": 4.0, "head_bits": 6},
}
"""Fields the schema does not name, as an owner hand-writes them."""


def set_artifact_fields(model_dir: Path, index: int, fields: dict[str, object]) -> None:
    """Add hand-written fields to one artifact entry of a record."""
    path = model_dir / RECORD_FILENAME
    record = json.loads(path.read_text(encoding="utf-8"))
    record["artifacts"][index].update(fields)
    path.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")


def artifact_json(model_dir: Path, index: int) -> dict[str, object]:
    """One artifact entry exactly as the record file holds it."""
    record = json.loads((model_dir / RECORD_FILENAME).read_text(encoding="utf-8"))
    entry: dict[str, object] = record["artifacts"][index]
    return entry


def standalone_derivative(archive_root: Path) -> Path:
    """``local-private/tiny-chat-exl3``: one null-source ``hf-snapshot``.

    The refusal cases (flag absent, ``false``, ``"true"``, ``1``) live in
    ``test_migrate_guards.py``; this shape always carries the real flag.
    """
    model_dir = build_directory(
        archive_root, LOCAL_ID, [("hf-snapshot", None, DERIVATIVE_PAYLOADS)]
    )
    set_artifact_fields(model_dir, 0, dict(DERIVATIVE_FIELDS))
    return model_dir


def mixed_derivative(archive_root: Path) -> Path:
    """``Qwen/tiny-chat`` holding a foreign quant plus a local derivative.

    Without the derivative this is a pure rename that removes the
    directory; the derivative belongs to ``Qwen/tiny-chat`` itself, so
    the directory has to survive as a split. Artifact 0 is the foreign
    ``gguf``, artifact 1 the derivative.
    """
    model_dir = build_directory(
        archive_root,
        RENAME_DIR_ID,
        [
            ("gguf", FOREIGN_ID, {Q4_REL: Q4, Q8_REL: Q8}),
            ("hf-snapshot", None, DERIVATIVE_PAYLOADS),
        ],
    )
    set_artifact_fields(model_dir, 1, DERIVATIVE_FIELDS)
    return model_dir


def set_marker(archive_root: Path, schema_version: int, min_reader: int | None = None) -> None:
    """Rewrite ``archive.json`` to a given marker (1 = pre-ADR-0003 layout)."""
    marker: dict[str, object] = {"tool": "llm-preserver", "schema_version": schema_version}
    if min_reader is not None:
        marker["min_reader_version"] = min_reader
    (archive_root / MARKER_FILENAME).write_text(json.dumps(marker), encoding="utf-8")


def marker_version(archive_root: Path) -> int:
    """The archive marker's ``schema_version``."""
    marker = json.loads((archive_root / MARKER_FILENAME).read_text(encoding="utf-8"))
    return int(marker["schema_version"])


def as_written(before: dict[str, object], after: dict[str, object]) -> dict[str, object]:
    """``after`` narrowed to the keys the hand-written ``before`` had.

    A record save adds the schema's own defaulted per-file fields
    (``revision: null`` and friends); those are the tool's, not the
    owner's. Top-level artifact keys are kept whole, so a dropped or
    added unknown field still shows as a difference. The one exception
    is schema 8's ``acquisition_scope``, which a save adds as an explicit
    null (spec 0041); a scope claimed for the entry still shows.
    """
    narrowed = dict(after)
    if "acquisition_scope" not in before and narrowed.get("acquisition_scope", "") is None:
        del narrowed["acquisition_scope"]
    before_files = before.get("files")
    after_files = after.get("files")
    if isinstance(before_files, list) and isinstance(after_files, list):
        narrowed["files"] = [
            {key: new.get(key, "<dropped>") for key in old}
            for old, new in zip(before_files, after_files, strict=False)
        ] + after_files[len(before_files) :]
    return narrowed
