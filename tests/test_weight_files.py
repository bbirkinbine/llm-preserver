"""Tests for spec 0027 pass 0: the public, widened weight predicate.

``selection.is_weight_file`` (formerly the private ``_is_weight_file``)
decides which changed files ``--replace`` must never touch, and which
files the every-weight confirmation counts. Spec 0027 widens it from
``.gguf .safetensors .bin .pt .pth`` to add ``.onnx``, ``.onnx_data``
(ONNX external data, which holds the weights of large ONNX models),
``.h5``, ``.msgpack``, ``.ckpt`` and ``.ot``. Matching is on the final
suffix, case-insensitively, so a weight with a doc stem (``README.bin``)
is a weight.

Pass 0 also moves ``derive_artifact_provenance`` into
``records/provenance.py``; the existing ``llm_preserver.records``
import keeps working, and the new module is importable on its own.
"""

import pytest

import llm_preserver.selection as selection
from llm_preserver.hub import RepoFile

SHA = "0" * 64

EXISTING_WEIGHT_SUFFIXES = [".gguf", ".safetensors", ".bin", ".pt", ".pth"]
NEW_WEIGHT_SUFFIXES = [".onnx", ".onnx_data", ".h5", ".msgpack", ".ckpt", ".ot"]


@pytest.mark.parametrize("suffix", EXISTING_WEIGHT_SUFFIXES + NEW_WEIGHT_SUFFIXES)
def test_is_weight_file_recognises_every_weight_suffix(suffix: str) -> None:
    assert selection.is_weight_file(f"model{suffix}") is True


@pytest.mark.parametrize("suffix", NEW_WEIGHT_SUFFIXES)
def test_is_weight_file_matches_new_suffixes_case_insensitively(suffix: str) -> None:
    assert selection.is_weight_file(f"MODEL{suffix.upper()}") is True


@pytest.mark.parametrize(
    "path",
    [
        "onnx/model.onnx",
        "onnx/model.onnx_data",
        "tf_model.h5",
        "flax_model.msgpack",
        "checkpoints/v1-5-pruned.ckpt",
        "rust_model.ot",
    ],
)
def test_is_weight_file_matches_nested_hub_paths(path: str) -> None:
    assert selection.is_weight_file(path) is True


def test_a_weight_with_a_doc_stem_is_a_weight() -> None:
    # Criterion 3: weights are excluded before the doc check, so the
    # predicate must not let a doc-looking stem hide a weight suffix.
    assert selection.is_weight_file("README.bin") is True


@pytest.mark.parametrize(
    "path",
    [
        "hf-snapshot/chat_template.jinja",
        "config.json",
        "generation_config.json",
        "tokenizer.json",
        "tokenizer_config.json",
        "README.md",
        "LICENSE",
        "onnx/model.onnx.json",
        "weights.h5.txt",
        "notes-about-onnx",
    ],
)
def test_is_weight_file_rejects_files_that_are_not_weights(path: str) -> None:
    assert selection.is_weight_file(path) is False


@pytest.mark.parametrize(
    ("first", "second"),
    [
        ("onnx/model.onnx", "onnx/model_quantized.onnx"),
        ("onnx/model.onnx_data", "onnx/model_fp16.onnx_data"),
        ("tf_model.h5", "tf_model_fp16.h5"),
        ("flax_model.msgpack", "flax_model-00002.msgpack"),
        ("v1-5-pruned.ckpt", "v1-5-pruned-emaonly.ckpt"),
        ("rust_model.ot", "rust_model_fp16.ot"),
    ],
)
def test_every_weight_confirmation_fires_for_new_weight_suffixes(first: str, second: str) -> None:
    files = [
        RepoFile(path=first, size=100, sha256=SHA),
        RepoFile(path=second, size=200, sha256=SHA),
        RepoFile(path="config.json", size=10, sha256=None),
        RepoFile(path="README.md", size=10, sha256=None),
    ]
    weights = [f for f in files if f.path in {first, second}]

    assert selection.selects_all_weights(files, weights) is True


def test_derive_artifact_provenance_is_importable_from_records_provenance() -> None:
    from llm_preserver.records import FileEntry
    from llm_preserver.records.provenance import derive_artifact_provenance

    verified = FileEntry(path="gguf/a.gguf", source="original", provenance="verified")
    local = FileEntry(path="gguf/README.md", source="original", provenance="hashed-locally")

    assert derive_artifact_provenance([verified]) == "verified"
    assert derive_artifact_provenance([verified, local]) == "hashed-locally"


def test_records_package_reexports_the_moved_provenance_function() -> None:
    import llm_preserver.records as records
    from llm_preserver.records import provenance

    assert records.derive_artifact_provenance is provenance.derive_artifact_provenance
