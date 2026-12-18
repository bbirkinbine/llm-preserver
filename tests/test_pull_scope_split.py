"""No whole-repo claim for an artifact that lacks some of the repo (spec 0041 D9).

Planning counts a file as archived when any artifact of the record names
it, so a whole-repo pull can succeed while its own artifact holds only
the files that were new. The other whole-repo rules are in
``test_pull_scope.py``.
"""

import pytest
from scope_shapes import COMMIT_A, COMMIT_B, edit_record, scope_of

from llm_preserver.archive import init_archive
from llm_preserver.pull import pull_model
from llm_preserver.records import load_record

REPO_ID = "acme/tiny-GGUF"
FIRST = [("tiny-Q4_K_M.gguf", b"q4", True), ("README.md", b"# tiny\n", False)]
ADDED = ("tiny-Q8_0.gguf", b"q8 bytes", True)


@pytest.mark.parametrize("runs", [1, 2], ids=["downloading", "then-a-no-op"])
def test_files_split_with_a_local_derivative_make_no_whole_repo_claim(
    tmp_path, fake_hub_factory, runs
):
    archive = tmp_path / "archive"
    init_archive(archive)
    model_dir = archive / "models" / "acme" / "tiny-GGUF"

    def whole_repo(files, commit):
        client = fake_hub_factory(files=files, repo_id=REPO_ID, base_model=None, commit=commit)
        pull_model(
            archive, REPO_ID, client, include=(), select_all=True, confirm=lambda prompt: True
        )

    whole_repo(FIRST, COMMIT_A)
    edit_record(
        model_dir,
        lambda data: data["artifacts"][0].update(
            source_repo=None, local_derivative=True, acquisition_scope=None
        ),
    )

    for _ in range(runs):
        whole_repo([*FIRST, ADDED], COMMIT_B)

    pulled = load_record(model_dir).artifacts[1]
    assert [entry.path for entry in pulled.files] == ["gguf/tiny-Q8_0.gguf"]
    assert scope_of(model_dir, 1) is None
