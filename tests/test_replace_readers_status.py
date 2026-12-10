"""Spec 0027 pass 5: ``status`` and superseded copies (criterion 12).

A superseded copy is kept history, not a gap in the live artifact, so a
hash-less one must not set ``missing_checksums``; its bytes are real
bytes on disk, so ``total_size`` still counts them. Each pair of tests
is differential: the same record shape with the hash-less entry live
must still report the gap, so a guard that skipped every entry fails.
Hand-built records (a pull always hashes, so a hash-less superseded
copy only arises from an older or foreign record); ``tmp_path`` only.
"""

import pytest

from llm_preserver.archive import init_archive, inventory


@pytest.fixture
def archive_root(tmp_path):
    root = tmp_path / "archive"
    init_archive(root)
    return root


def file_dict(path: str, sha256: str | None, size: int, **fields: object) -> dict:
    data = {"path": path, "sha256": sha256, "size": size, "source": "original"}
    data.update(fields)
    return data


def summary_for(archive_root, write_model, sample_record_dict, files: list[dict]):
    record = sample_record_dict(record_schema_version=5)
    record["artifacts"][0]["files"] = files
    write_model(archive_root, record)
    [summary] = inventory(archive_root)
    return summary


SUPERSEDED_FIELDS = {"superseded_from": "gguf/README.md", "superseded_on": "2026-11-20"}


def test_a_hashless_superseded_copy_is_not_a_missing_checksum(
    archive_root, write_model, sample_record_dict
):
    summary = summary_for(
        archive_root,
        write_model,
        sample_record_dict,
        [
            file_dict("gguf/README.md", "1" * 64, 100),
            file_dict("gguf/README.md.superseded-2026-11-20", None, 40, **SUPERSEDED_FIELDS),
        ],
    )

    assert summary.missing_checksums is False


def test_a_hashless_live_file_is_still_a_missing_checksum(
    archive_root, write_model, sample_record_dict
):
    # The differential half: the same shape with the hash-less entry
    # live must still report the gap, so the skip is scoped to superseded.
    summary = summary_for(
        archive_root,
        write_model,
        sample_record_dict,
        [
            file_dict("gguf/README.md", None, 100),
            file_dict("gguf/README.md.superseded-2026-11-20", "1" * 64, 40, **SUPERSEDED_FIELDS),
        ],
    )

    assert summary.missing_checksums is True


def test_total_size_still_counts_the_superseded_copy(archive_root, write_model, sample_record_dict):
    summary = summary_for(
        archive_root,
        write_model,
        sample_record_dict,
        [
            file_dict("gguf/README.md", "1" * 64, 100),
            file_dict("gguf/README.md.superseded-2026-11-20", None, 40, **SUPERSEDED_FIELDS),
        ],
    )

    assert summary.total_size == 140
