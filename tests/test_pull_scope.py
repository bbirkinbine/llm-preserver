"""Which scope a pull records on its artifact (spec 0041 criterion 11).

``whole-repo`` means one pull's whole tree is archived, at the commit it
was recorded at; ``selective`` means the artifact began as a selection;
null means unknown. The scope is never guessed: a capped whole-repo pull
that left files out (spec 0029) claims nothing until a run completes it,
and a selective pull into an existing artifact changes nothing.

The plain-HTTP limit is patched down to 50 bytes for the capped tests,
as in ``test_pull_prepare_defer.py``, so the deferred file has an honest,
tiny body. The CLI's final lines are in ``test_cli_pull_scope.py``.

Expected red (test-first): ``ArtifactEntry`` has no ``acquisition_scope``
(AttributeError), and ``pull_model`` takes no ``on_scope_recorded``.
"""

import hashlib
import json

import pytest
from huggingface_hub import constants as hf_constants
from scope_shapes import (
    COMMIT_A,
    COMMIT_B,
    SELECTIVE_A,
    WHOLE_A,
    WHOLE_B,
    edit_record,
    plant_scope,
    scope_of,
)

import llm_preserver.pull as pull_module
import llm_preserver.pull_noop as noop_module
from llm_preserver.archive import init_archive
from llm_preserver.records import MANIFEST_FILENAME, RECORD_FILENAME, load_record

REPO_ID = "acme/tiny-GGUF"
SMALL = "tiny-Q4_K_M.gguf"
BIG = "tiny-Q8_0.gguf"
LIMIT = 50
FILES = [
    (SMALL, b"s" * 10, True),
    (BIG, b"b" * (LIMIT + 50), True),
    ("README.md", b"# tiny\n", False),
]
ONLY_SMALL = ["*Q4_K_M*"]
ONLY_BIG = ["*Q8_0*"]


@pytest.fixture
def archive(tmp_path):
    root = tmp_path / "archive"
    init_archive(root)
    return root


@pytest.fixture
def model_dir(archive):
    return archive / "models" / "acme" / "tiny-GGUF"


@pytest.fixture
def small_limit(monkeypatch):
    """Make ``BIG`` the one file a capped pull defers."""
    monkeypatch.setattr(hf_constants, "MAX_HTTP_DOWNLOAD_SIZE", LIMIT)


@pytest.fixture
def saves(monkeypatch):
    """Every record write, counted: an identical rewrite leaves identical bytes."""
    writes: list[object] = []
    for module in (pull_module, noop_module):
        real_save = module.save_record

        def counted(record, model_dir, real_save=real_save):
            writes.append(model_dir)
            return real_save(record, model_dir)

        monkeypatch.setattr(module, "save_record", counted)
    return writes


@pytest.fixture
def pull(archive, fake_hub_factory):
    """Run one pull at ``commit`` and return the paths it downloaded."""

    def run(commit=COMMIT_A, **kwargs):
        client = fake_hub_factory(files=FILES, repo_id=REPO_ID, base_model=None, commit=commit)
        kwargs.setdefault("confirm", lambda prompt: True)
        pull_module.pull_model(archive, REPO_ID, client, **kwargs)
        return client.download_calls

    return run


@pytest.fixture
def selective(pull):
    return lambda include, commit=COMMIT_A, **kw: pull(commit, include=include, **kw)


@pytest.fixture
def whole_repo(pull):
    return lambda commit=COMMIT_A, **kw: pull(commit, include=(), select_all=True, **kw)


def scope_name(scope):
    return "unknown" if scope is None else scope[0]


def recorded_names(model_dir):
    files = [entry for artifact in load_record(model_dir).artifacts for entry in artifact.files]
    return {entry.path.rpartition("/")[2] for entry in files}


# --- pulls that move bytes ---------------------------------------------


@pytest.mark.parametrize("capped", [False, True], ids=["uncapped", "capped-nothing-deferred"])
def test_a_whole_repo_pull_records_whole_repo_at_its_commit(whole_repo, model_dir, capped):
    whole_repo(COMMIT_B, defer_over_http_limit=capped)

    assert scope_of(model_dir) == WHOLE_B


@pytest.mark.parametrize("include", [ONLY_SMALL, ["*"]], ids=["one-quant", "every-file"])
def test_a_selective_pull_of_a_new_artifact_records_selective(selective, model_dir, include):
    selective(include)

    assert scope_of(model_dir) == SELECTIVE_A


@pytest.mark.parametrize("prior", [WHOLE_A, SELECTIVE_A, None], ids=scope_name)
def test_a_selective_pull_into_an_existing_artifact_leaves_its_scope(selective, model_dir, prior):
    selective(ONLY_SMALL)
    plant_scope(model_dir, prior)

    selective(ONLY_BIG, COMMIT_B)

    assert recorded_names(model_dir) >= {SMALL, BIG}
    assert scope_of(model_dir) == prior


@pytest.mark.parametrize("prior", [SELECTIVE_A, WHOLE_A, None], ids=scope_name)
def test_a_whole_repo_run_that_downloads_records_the_new_commit(
    selective, whole_repo, model_dir, prior
):
    selective(ONLY_SMALL)
    plant_scope(model_dir, prior)

    downloaded = whole_repo(COMMIT_B)

    assert BIG in downloaded
    assert scope_of(model_dir) == WHOLE_B


# --- capped pulls that defer files (spec 0029) -------------------------


@pytest.mark.parametrize("runs", [1, 2], ids=["first-run", "no-op-rerun"])
@pytest.mark.parametrize("prior", [None, SELECTIVE_A], ids=["new-artifact", "selective"])
def test_a_whole_repo_pull_that_deferred_files_claims_no_whole_repo(
    selective, whole_repo, model_dir, small_limit, prior, runs
):
    if prior is not None:
        selective(ONLY_SMALL)

    for _ in range(runs):
        whole_repo(COMMIT_B, defer_over_http_limit=True)

    assert BIG not in recorded_names(model_dir)
    assert scope_of(model_dir) == prior


def test_an_uncapped_whole_repo_run_completes_a_capped_one(whole_repo, model_dir, small_limit):
    whole_repo(COMMIT_A, defer_over_http_limit=True)

    assert whole_repo(COMMIT_B) == [BIG]
    assert scope_of(model_dir) == WHOLE_B


# --- runs with nothing to download -------------------------------------


@pytest.mark.parametrize("prior", [None, SELECTIVE_A], ids=["unknown", "selective"])
def test_a_no_op_whole_repo_run_records_the_scope_in_one_write(whole_repo, model_dir, saves, prior):
    whole_repo(COMMIT_A)
    plant_scope(model_dir, prior)
    saves.clear()

    assert whole_repo(COMMIT_B) == []

    assert scope_of(model_dir) == WHOLE_B
    assert len(saves) == 1


def test_a_no_op_whole_repo_run_at_a_newer_commit_does_not_rewrite_the_scope(
    whole_repo, model_dir, saves
):
    whole_repo(COMMIT_A)
    saves.clear()

    whole_repo(COMMIT_B)

    assert saves == []
    assert scope_of(model_dir) == WHOLE_A


def test_a_no_op_selective_run_leaves_an_unknown_scope_unwritten(selective, model_dir, saves):
    selective(ONLY_SMALL)
    plant_scope(model_dir, None)
    saves.clear()

    selective(ONLY_SMALL, COMMIT_B)

    assert saves == []
    assert scope_of(model_dir) is None


@pytest.mark.parametrize("v1_era", [False, True], ids=["source-known", "source-null"])
def test_a_no_op_whole_repo_run_records_only_the_artifact_it_selected(
    whole_repo, model_dir, v1_era
):
    whole_repo(COMMIT_A)
    plant_scope(model_dir, None)

    def edit(data):
        if v1_era:
            data["artifacts"][0]["source_repo"] = None
        data["artifacts"].insert(0, {"format": "mlx", "provenance": "unverified", "files": []})

    edit_record(model_dir, edit)

    whole_repo(COMMIT_B)

    assert (scope_of(model_dir, 0), scope_of(model_dir, 1)) == (None, WHOLE_B)


def test_a_no_op_whole_repo_run_claims_nothing_about_a_local_derivative(
    whole_repo, model_dir, saves
):
    # Spec 0032 decision B: an entry its owner flagged is never hub history.
    whole_repo(COMMIT_A)
    plant_scope(model_dir, None)
    edit_record(
        model_dir,
        lambda data: data["artifacts"][0].update(source_repo=None, local_derivative=True),
    )
    saves.clear()

    whole_repo(COMMIT_B)

    assert saves == []
    assert scope_of(model_dir) is None


@pytest.mark.parametrize(
    ("prior", "roles", "expected"),
    [
        pytest.param(None, [], {"scope"}, id="scope-only"),
        pytest.param(None, ["coding"], {"scope", "metadata"}, id="scope-and-metadata"),
        pytest.param(WHOLE_A, ["coding"], {"metadata"}, id="metadata-only"),
    ],
)
def test_a_no_op_whole_repo_run_reports_each_thing_it_recorded(
    whole_repo, model_dir, saves, prior, roles, expected
):
    whole_repo(COMMIT_A)
    plant_scope(model_dir, prior)
    saves.clear()
    fired: list[str] = []

    whole_repo(
        COMMIT_B,
        roles=roles,
        on_no_op=lambda: fired.append("no-op"),
        on_metadata_only=lambda: fired.append("metadata"),
        on_scope_recorded=lambda: fired.append("scope"),
    )

    assert sorted(fired) == sorted(expected)
    assert load_record(model_dir).roles == roles
    assert len(saves) == 1


def test_the_manifest_matches_the_record_after_a_scope_only_write(whole_repo, model_dir):
    whole_repo(COMMIT_A)
    plant_scope(model_dir, None)

    whole_repo(COMMIT_B)

    record_bytes = (model_dir / RECORD_FILENAME).read_bytes()
    recorded = json.loads(record_bytes)["artifacts"][0].get("acquisition_scope")
    assert recorded == {"scope": "whole-repo", "revision": COMMIT_B}
    manifest = (model_dir / MANIFEST_FILENAME).read_text(encoding="utf-8").splitlines()
    assert f"{hashlib.sha256(record_bytes).hexdigest()}  {RECORD_FILENAME}" in manifest
