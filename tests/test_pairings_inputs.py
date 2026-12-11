"""Reading ``--file`` and ``--depends`` (spec 0033 criteria 1-3, plan read-back).

Parsing is pinned on ``llm_preserver.pairings.inputs``:
``split_file_arg(text) -> (path, role)`` splits at the *last* ``:``
(a path may hold ``:``); ``split_depends_arg(text) -> (url, sha)``
splits at the *last* ``@`` (a source URL never holds ``@``). Both raise
``ValueError`` on a malformed argument.

The file-resolution rules need an archive, so they are pinned through
``add_pairing`` (``pairing_shapes``): a path in MODEL_ID's record
belongs to MODEL_ID; otherwise ``OWNER/REPO/PATH`` names a companion;
both readings resolving is refused as ambiguous; exactly one ``primary``
and it belongs to MODEL_ID; duplicate inputs are refused. Every refusal
is exit 2 and writes nothing.

Expected red (test-first): ``llm_preserver.pairings`` does not exist
(ModuleNotFoundError naming the planned module).
"""

from pathlib import Path

import pytest
from migrate_shapes import Q4, Q4_REL, sha256_hex
from pairing_shapes import (
    COMPANION,
    COMPANION_ARG,
    COMPANION_ID,
    COMPANION_REL,
    MMPROJ_REL,
    MODEL_ID,
    NESTED_REL,
    Shelf,
    model_pairings,
    pair,
    problem_inputs,
    read_pairing,
    refused,
    request,
    shelf,
)

SHA = "ab" * 20


@pytest.fixture
def arch(tmp_path: Path) -> Shelf:
    return shelf(tmp_path)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("gguf/model.gguf:primary", ("gguf/model.gguf", "primary")),
        ("gguf/odd:name.gguf:draft", ("gguf/odd:name.gguf", "draft")),
        ("other/repo/gguf/mmproj.gguf:projector", ("other/repo/gguf/mmproj.gguf", "projector")),
    ],
)
def test_a_file_argument_splits_at_its_last_colon(text: str, expected: tuple[str, str]) -> None:
    from llm_preserver.pairings.inputs import split_file_arg

    assert split_file_arg(text) == expected


@pytest.mark.parametrize(
    "text", ["gguf/model.gguf", "gguf/model.gguf:", "gguf/model.gguf:weights", ":primary"]
)
def test_a_file_argument_without_a_path_and_a_known_role_is_refused(text: str) -> None:
    from llm_preserver.pairings.inputs import split_file_arg

    with pytest.raises(ValueError):
        split_file_arg(text)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (
            f"https://github.com/acme/gpu-helper@{SHA}",
            ("https://github.com/acme/gpu-helper", SHA),
        ),
        (f"file:///up/a@b/repo.git@{SHA}", ("file:///up/a@b/repo.git", SHA)),
    ],
)
def test_a_depends_argument_splits_at_its_last_at(text: str, expected: tuple[str, str]) -> None:
    from llm_preserver.pairings.inputs import split_depends_arg

    assert split_depends_arg(text) == expected


@pytest.mark.parametrize("text", ["https://github.com/acme/gpu-helper", f"@{SHA}", "url@"])
def test_a_depends_argument_without_url_and_sha_is_refused(text: str) -> None:
    from llm_preserver.pairings.inputs import split_depends_arg

    with pytest.raises(ValueError):
        split_depends_arg(text)


def test_a_path_in_the_model_record_is_stored_as_the_models_own_file(arch: Shelf) -> None:
    result = pair(arch.root, request(arch, files=[f"{Q4_REL}:primary", f"{MMPROJ_REL}:projector"]))

    stored = read_pairing(model_pairings(arch.root)[0])
    assert result.exit_code == 0  # type: ignore[attr-defined]
    assert [(f["role"], f["ref"]["kind"], f["ref"]["target"]) for f in stored["files"]] == [
        ("primary", "model-file", f"{MODEL_ID}/{Q4_REL}"),
        ("projector", "model-file", f"{MODEL_ID}/{MMPROJ_REL}"),
    ]
    assert stored["files"][0]["ref"]["pin"] == sha256_hex(Q4)


def test_owner_repo_path_names_a_companion_models_file(arch: Shelf) -> None:
    pair(arch.root, request(arch, files=[f"{Q4_REL}:primary", f"{COMPANION_ARG}:draft"]))

    stored = read_pairing(model_pairings(arch.root)[0])
    (draft,) = [f["ref"] for f in stored["files"] if f["role"] == "draft"]
    assert draft["target"] == f"{COMPANION_ID}/{COMPANION_REL}"
    assert draft["pin"] == sha256_hex(COMPANION)
    # Keyed by the primary's model, not the companion's.
    assert model_pairings(arch.root, COMPANION_ID) == []


def test_a_path_that_reads_as_both_own_and_companion_is_refused_as_ambiguous(
    arch: Shelf,
) -> None:
    error = refused(arch.root, request(arch, files=[f"{Q4_REL}:primary", f"{NESTED_REL}:draft"]))

    assert error.exit_code == 2  # type: ignore[attr-defined]
    (problem,) = error.problems  # type: ignore[attr-defined]
    assert NESTED_REL in problem.input
    assert "ambiguous" in problem.detail.lower()
    assert not (arch.root / "pairings").exists()


@pytest.mark.parametrize(
    "files",
    [
        [f"{MMPROJ_REL}:projector"],  # no primary
        [f"{Q4_REL}:primary", f"{MMPROJ_REL}:primary"],  # two primaries
        [f"{COMPANION_ARG}:primary", f"{MMPROJ_REL}:projector"],  # primary from another model
        [],  # no files at all
    ],
)
def test_a_pairing_needs_exactly_one_primary_from_the_model_it_is_keyed_by(
    arch: Shelf, files: list[str]
) -> None:
    error = refused(arch.root, request(arch, files=files))

    assert error.exit_code == 2  # type: ignore[attr-defined]
    assert not (arch.root / "pairings").exists()


@pytest.mark.parametrize("duplicate", ["file", "alias", "depends"])
def test_a_repeated_input_is_refused(arch: Shelf, duplicate: str) -> None:
    # "alias" names the same archived file through the OWNER/REPO/PATH form.
    dep = f"{arch.dep.url}@{arch.dep_sha}"
    files = [f"{Q4_REL}:primary", f"{MMPROJ_REL}:projector"]
    depends = [dep]
    if duplicate == "file":
        files.append(f"{MMPROJ_REL}:other")
    elif duplicate == "alias":
        files.append(f"{MODEL_ID}/{MMPROJ_REL}:other")
    else:
        depends.append(dep)

    error = refused(arch.root, request(arch, files=files, depends=depends))

    assert error.exit_code == 2  # type: ignore[attr-defined]
    repeated = arch.dep_sha if duplicate == "depends" else MMPROJ_REL
    assert any(repeated in text for text in problem_inputs(error))
    assert not (arch.root / "pairings").exists()


def test_an_unknown_model_id_is_refused(arch: Shelf) -> None:
    error = refused(arch.root, request(arch, model_id="acme/not-archived"))

    assert error.exit_code == 2  # type: ignore[attr-defined]
    assert any("acme/not-archived" in text for text in problem_inputs(error))


@pytest.mark.parametrize("which", ["model", "companion"])
def test_an_id_spelled_unlike_its_archived_directory_is_refused(arch: Shelf, which: str) -> None:
    # On a case-insensitive filesystem ACME/TINY-CHAT opens acme/tiny-chat;
    # storing that spelling would make a reference no other host resolves.
    if which == "model":
        req = request(arch, model_id=MODEL_ID.upper(), files=[f"{Q4_REL}:primary"])
        typed = MODEL_ID.upper()
    else:
        typed = "OTHER/tiny-chat-GGUF"
        req = request(arch, files=[f"{Q4_REL}:primary", f"{typed}/gguf/tiny-chat-Q6_K.gguf:draft"])

    error = refused(arch.root, req)

    assert error.exit_code == 2  # type: ignore[attr-defined]
    assert any(typed in text for text in problem_inputs(error))
    assert not (arch.root / "pairings").exists()
