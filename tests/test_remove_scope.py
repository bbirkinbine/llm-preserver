"""What a pattern ``remove`` does to the acquisition scope (spec 0041 criterion 11).

Deleting a live file of a ``whole-repo`` artifact resets that artifact
to unknown: the record must not claim a whole repo that is gone. A
superseded copy (spec 0027) and an unrecorded stray were never part of
the repo's tree, so removing those changes nothing. ``selective`` stays
true however many files go.

Expected red (test-first): ``acquisition_scope`` is an unknown extra, so
it is neither typed nor reset.
"""

import hashlib

import pytest
from scope_shapes import SELECTIVE_A, WHOLE_A, Scope, scope_json, scope_of

from llm_preserver.archive import init_archive
from llm_preserver.records import load_record
from llm_preserver.remove import execute_removal, plan_removal

MODEL_ID = "acme/tiny-chat"
Q4 = "gguf/tiny-chat-Q4_K_M.gguf"
Q8 = "gguf/tiny-chat-Q8_0.gguf"
README = "gguf/README.md"
OLD_README = "gguf/README.md.superseded-2026-12-01"
STRAY = "gguf/stray.bin"
CONFIG = "hf-snapshot/config.json"
TOKENIZER = "hf-snapshot/tokenizer.json"


def entry_for(path: str) -> dict[str, object]:
    content = path.encode("utf-8")
    entry: dict[str, object] = {
        "path": path,
        "sha256": hashlib.sha256(content).hexdigest(),
        "size": len(content),
        "source": "original",
    }
    if path == OLD_README:
        entry |= {"superseded_from": README, "superseded_on": "2026-12-01"}
    return entry


@pytest.fixture
def remove(tmp_path, write_model, sample_record_dict):
    """Plant a GGUF and a snapshot artifact, both of ``scope``, and remove a pattern."""
    root = tmp_path / "archive"
    init_archive(root)

    def run(pattern: str, scope: Scope):
        record = sample_record_dict()
        (gguf,) = record["artifacts"]
        gguf["acquisition_scope"] = scope_json(scope)
        gguf["files"] = [entry_for(path) for path in (Q4, Q8, README, OLD_README)]
        snapshot = {**gguf, "format": "hf-snapshot", "quantization": None}
        snapshot["files"] = [entry_for(path) for path in (CONFIG, TOKENIZER)]
        record["artifacts"] = [gguf, snapshot]
        model_dir = write_model(root, record)
        for path in (Q4, Q8, README, OLD_README, STRAY, CONFIG, TOKENIZER):
            (model_dir / path).parent.mkdir(exist_ok=True)
            (model_dir / path).write_bytes(path.encode("utf-8"))
        plan = plan_removal(root, MODEL_ID, [pattern])
        execute_removal(root, plan)
        assert [p.path for p in plan.files if (model_dir / p.path).exists()] == []
        return model_dir, {planned.path for planned in plan.files}

    return run


@pytest.mark.parametrize(
    ("pattern", "removed", "before", "after"),
    [
        pytest.param("*Q4_K_M*", {Q4}, WHOLE_A, None, id="live-weight"),
        pytest.param("*README.md", {README}, WHOLE_A, None, id="live-doc"),
        pytest.param("*README*", {README, OLD_README}, WHOLE_A, None, id="live-and-superseded"),
        pytest.param("*.superseded-*", {OLD_README}, WHOLE_A, WHOLE_A, id="superseded-only"),
        pytest.param("*stray*", {STRAY}, WHOLE_A, WHOLE_A, id="unrecorded-stray-only"),
        pytest.param("*Q4_K_M*", {Q4}, SELECTIVE_A, SELECTIVE_A, id="selective"),
    ],
)
def test_removing_a_live_file_resets_only_a_whole_repo_scope(
    remove, pattern, removed, before, after
):
    model_dir, removed_paths = remove(pattern, before)

    assert removed_paths == removed
    assert scope_of(model_dir) == after


def test_removing_from_one_artifact_leaves_the_others_scope(remove):
    model_dir, _ = remove("*tokenizer.json", WHOLE_A)

    assert [artifact.format for artifact in load_record(model_dir).artifacts] == [
        "gguf",
        "hf-snapshot",
    ]
    assert (scope_of(model_dir, 0), scope_of(model_dir, 1)) == (WHOLE_A, None)
