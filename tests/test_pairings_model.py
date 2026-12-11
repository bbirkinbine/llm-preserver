"""``pairing.json``: the immutable record of one pairing (spec 0033 7, 10).

API pinned here (``llm_preserver.pairings.models``): ``PairingFile``
(a Pydantic model; ``schema_version`` 1), ``load_pairing(directory)``
reading ``<directory>/pairing.json``, and two refusals:
``PairingReadError`` (unreadable or not a valid pairing) and its
subclass ``PairingNewerError`` (a ``schema_version`` newer than this
tool: reported as newer, never as corrupt; the issue #69 precedent
``load_sources`` follows).

Expected red (test-first): ``llm_preserver.pairings`` does not exist
(ModuleNotFoundError naming the planned module).
"""

import copy
import json
from pathlib import Path

import pytest
from pydantic import ValidationError

ENGINE_SHA = "ab" * 20
DEP_SHA = "cd" * 20
FILE_SHA = "0123456789abcdef" * 4
MMPROJ_SHA = "fedcba9876543210" * 4

TOP_LEVEL = {
    "schema_version",
    "id",
    "model_id",
    "created_at",
    "engine",
    "depends",
    "files",
    "launch",
    "note",
    "dirty",
    "patch",
    "copies",
}


def commit_ref(url: str, sha: str) -> dict[str, object]:
    return {
        "ref_version": 1,
        "kind": "commit",
        "target": url,
        "pin": sha,
        "target_schema_version": 1,
    }


def file_ref(target: str, sha: str) -> dict[str, object]:
    return {
        "ref_version": 1,
        "kind": "model-file",
        "target": target,
        "pin": sha,
        "target_schema_version": 6,
    }


def sample() -> dict[str, object]:
    """A valid schema-1 ``pairing.json`` in its JSON shape."""
    return {
        "schema_version": 1,
        "id": "2026-12-11-llama.cpp",
        "model_id": "acme/tiny-chat",
        "created_at": "2026-12-11T10:00:00Z",
        "engine": commit_ref("https://github.com/ggml-org/llama.cpp", ENGINE_SHA),
        "depends": [commit_ref("https://github.com/acme/gpu-helper", DEP_SHA)],
        "files": [
            {"role": "primary", "ref": file_ref("acme/tiny-chat/gguf/q4.gguf", FILE_SHA)},
            {"role": "projector", "ref": file_ref("acme/tiny-chat/gguf/mmproj.gguf", MMPROJ_SHA)},
        ],
        "launch": './llama-server -m "$MODEL" --jinja',
        "note": "2x 24GB GPUs, driver 5xx\nhelper module loaded",
        "dirty": False,
        "patch": None,
        "copies": [],
    }


def write(directory: Path, content: object) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "pairing.json").write_text(json.dumps(content), encoding="utf-8")
    return directory


def test_a_pairing_file_round_trips_through_load_pairing(tmp_path: Path) -> None:
    from llm_preserver.pairings.models import PairingFile, load_pairing

    loaded = load_pairing(write(tmp_path / "p", sample()))

    dumped = loaded.model_dump(mode="json")
    assert set(dumped) == TOP_LEVEL
    assert dumped["schema_version"] == 1
    assert dumped["engine"] == sample()["engine"]
    assert dumped["depends"] == sample()["depends"]
    assert dumped["files"] == sample()["files"]
    assert (dumped["launch"], dumped["note"]) == (sample()["launch"], sample()["note"])
    assert PairingFile.model_validate(dumped) == loaded


@pytest.mark.parametrize("roles", [["projector"], ["primary", "primary"], []])
def test_a_pairing_needs_exactly_one_primary_file(roles: list[str]) -> None:
    from llm_preserver.pairings.models import PairingFile

    content = sample()
    content["files"] = [
        {"role": role, "ref": file_ref(f"acme/tiny-chat/f{index}.gguf", FILE_SHA)}
        for index, role in enumerate(roles)
    ]

    with pytest.raises(ValidationError):
        PairingFile.model_validate(content)


@pytest.mark.parametrize(
    "role", ["primary", "projector", "draft", "adapter", "encoder", "vae", "other"]
)
def test_every_role_of_criterion_2_is_accepted(role: str) -> None:
    from llm_preserver.pairings.models import PairingFile

    content = sample()
    files = content["files"]
    assert isinstance(files, list)
    files.append({"role": role, "ref": file_ref("other/tiny-chat-GGUF/q6.gguf", FILE_SHA)})
    if role == "primary":
        files[0]["role"] = "other"

    loaded = PairingFile.model_validate(content)

    assert [f["role"] for f in loaded.model_dump(mode="json")["files"]][-1] == role


def test_a_role_outside_criterion_2_is_refused() -> None:
    from llm_preserver.pairings.models import PairingFile

    content = copy.deepcopy(sample())
    content["files"][1]["role"] = "weights"  # type: ignore[index]

    with pytest.raises(ValidationError):
        PairingFile.model_validate(content)


@pytest.mark.parametrize(
    "content",
    [
        {**sample(), "schema_version": 2},
        # A future shape this tool cannot validate is still "newer".
        {"schema_version": 2, "routes": [{"renamed": "in a later version"}]},
    ],
)
def test_a_newer_pairing_is_reported_as_newer_not_corrupt(tmp_path: Path, content: object) -> None:
    from llm_preserver.pairings.models import PairingNewerError, load_pairing

    with pytest.raises(PairingNewerError) as info:
        load_pairing(write(tmp_path / "p", content))

    message = str(info.value).lower()
    assert "newer" in message
    assert "corrupt" not in message


@pytest.mark.parametrize(
    "content",
    [
        "{not json",
        {key: value for key, value in sample().items() if key != "engine"},
        {**sample(), "schema_version": "one"},
    ],
)
def test_an_unreadable_pairing_is_a_read_error_not_newer(tmp_path: Path, content: object) -> None:
    from llm_preserver.pairings.models import PairingNewerError, PairingReadError, load_pairing

    directory = tmp_path / "p"
    directory.mkdir()
    text = content if isinstance(content, str) else json.dumps(content)
    (directory / "pairing.json").write_text(text, encoding="utf-8")

    with pytest.raises(PairingReadError) as info:
        load_pairing(directory)

    assert not isinstance(info.value, PairingNewerError)
