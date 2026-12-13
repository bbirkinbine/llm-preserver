"""``pairing.json`` rules for a file of a produced version (spec 0037 criteria 4, 5).

API pinned here (``llm_preserver.pairings.models``): ``PairedFile``
gains ``version``, a ``produced`` :class:`~llm_preserver.references.Reference`
(target ``@NS/NAME/v<N>``, pinned by the version's recipe SHA-256).
A file whose ``model-file`` target is ``@NS/NAME/v<N>/PATH`` needs a
``version`` naming exactly ``@NS/NAME/v<N>``; a hub file has none, and
a hub file's dump carries no ``version`` key at all (not ``null``).
``PAIRING_SCHEMA_VERSION`` is 2: a pairing holding a produced file is
schema 2 and ``to_json_text`` adds ``min_reader_version: 2``; schema 1
holding a produced file is invalid; a hub-only pairing stays schema 1,
byte for byte. ``content_key`` includes each version pin.

Expected red (test-first): the produced-file baseline is refused by
today's model (``ValidationError``: an ``@`` target, or ``version`` as
an extra field), the behavior this spec lifts. The schema-1 golden
passes today and must keep passing.
"""

import copy
import json
from pathlib import Path

import pytest
from pydantic import ValidationError

PRODUCED_ID = "@acme/tiny-chat-q4"
VERSION = f"{PRODUCED_ID}/v1"
ENGINE_SHA = "ab" * 20
FILE_SHA = "0123456789abcdef" * 4
RECIPE_SHA = "fedcba9876543210" * 4
OTHER_RECIPE_SHA = "11" * 32


def reference(kind: str, target: str, pin: str, target_schema_version: int) -> dict[str, object]:
    return {
        "ref_version": 1,
        "kind": kind,
        "target": target,
        "pin": pin,
        "target_schema_version": target_schema_version,
    }


def hub_only() -> dict[str, object]:
    """A minimal valid hub-only schema-1 ``pairing.json``."""
    return {
        "schema_version": 1,
        "id": "2026-12-12-llama.cpp",
        "model_id": "acme/tiny-chat",
        "created_at": "2026-12-12T10:00:00Z",
        "engine": reference("commit", "https://github.com/ggml-org/llama.cpp", ENGINE_SHA, 1),
        "depends": [],
        "files": [
            {
                "role": "primary",
                "ref": reference("model-file", "acme/tiny-chat/gguf/q4.gguf", FILE_SHA, 6),
            }
        ],
        "launch": None,
        "note": None,
    }


def produced_file(version: str = VERSION, pin: str = RECIPE_SHA) -> dict[str, object]:
    """A paired file of ``version``, with its two pins."""
    return {
        "role": "primary",
        "ref": reference("model-file", f"{version}/gguf/q4.gguf", FILE_SHA, 6),
        "version": reference("produced", version, pin, 1),
    }


def produced() -> dict[str, object]:
    """A valid schema-2 pairing filed under a produced id, with its file's version pin."""
    return {
        **hub_only(),
        "schema_version": 2,
        "model_id": PRODUCED_ID,
        "files": [produced_file()],
    }


# The canonical text of ``hub_only()``, captured from the schema-1 writer
# before spec 0037: no "version" key, no "min_reader_version" key.
HUB_ONLY_GOLDEN = """{
  "created_at": "2026-12-12T10:00:00Z",
  "depends": [],
  "engine": {
    "kind": "commit",
    "pin": "abababababababababababababababababababab",
    "ref_version": 1,
    "target": "https://github.com/ggml-org/llama.cpp",
    "target_schema_version": 1
  },
  "files": [
    {
      "ref": {
        "kind": "model-file",
        "pin": "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef",
        "ref_version": 1,
        "target": "acme/tiny-chat/gguf/q4.gguf",
        "target_schema_version": 6
      },
      "role": "primary"
    }
  ],
  "id": "2026-12-12-llama.cpp",
  "launch": null,
  "model_id": "acme/tiny-chat",
  "note": null,
  "schema_version": 1
}
"""


def test_a_hub_only_pairing_is_written_as_schema_one_byte_for_byte() -> None:
    from llm_preserver.pairings.models import PairingFile

    assert PairingFile.model_validate(hub_only()).to_json_text() == HUB_ONLY_GOLDEN


def test_a_produced_file_keeps_its_version_pin_through_validation() -> None:
    from llm_preserver.pairings.models import PairingFile

    loaded = PairingFile.model_validate(produced())

    (paired,) = loaded.model_dump(mode="json")["files"]
    assert paired == produced_file()


def _no_version(content: dict) -> None:
    del content["files"][0]["version"]


def _other_version(content: dict) -> None:
    content["files"][0]["version"]["target"] = f"{PRODUCED_ID}/v2"


def _other_id(content: dict) -> None:
    content["files"][0]["version"]["target"] = "@acme/someone-else/v1"


def _not_produced_kind(content: dict) -> None:
    content["files"][0]["version"] = reference("model-file", f"{VERSION}/gguf/q4.gguf", FILE_SHA, 6)


def _hub_file_with_version(content: dict) -> None:
    content["files"].append(
        {
            "role": "draft",
            "ref": reference("model-file", "other/tiny-chat-GGUF/q6.gguf", FILE_SHA, 6),
            "version": reference("produced", VERSION, RECIPE_SHA, 1),
        }
    )


def _schema_one(content: dict) -> None:
    content["schema_version"] = 1


@pytest.mark.parametrize(
    "spoil",
    [
        _no_version,
        _other_version,
        _other_id,
        _not_produced_kind,
        _hub_file_with_version,
        _schema_one,
    ],
    ids=lambda spoil: spoil.__name__.lstrip("_"),
)
def test_a_produced_file_needs_a_produced_pin_on_its_own_version_and_a_hub_file_has_none(
    spoil: object,
) -> None:
    from llm_preserver.pairings.models import PairingFile

    PairingFile.model_validate(produced())  # precondition: the unspoiled pairing is valid
    content = copy.deepcopy(produced())
    spoil(content)  # type: ignore[operator]

    with pytest.raises(ValidationError):
        PairingFile.model_validate(content)


def test_a_pairing_with_a_produced_file_is_written_as_schema_two_for_readers_of_two(
    tmp_path: Path,
) -> None:
    from llm_preserver.pairings.models import PairingFile, load_pairing

    pairing = PairingFile.model_validate(produced())

    text = pairing.to_json_text()

    written = json.loads(text)
    assert (written["schema_version"], written["min_reader_version"]) == (2, 2)
    assert written["files"][0]["version"]["pin"] == RECIPE_SHA
    directory = tmp_path / "p"
    directory.mkdir()
    (directory / "pairing.json").write_text(text, encoding="utf-8")
    assert load_pairing(directory) == pairing


def test_a_schema_one_reader_meeting_a_written_schema_two_pairing_reports_it_newer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from llm_preserver.pairings.models import PairingFile, PairingNewerError, load_pairing

    directory = tmp_path / "p"
    directory.mkdir()
    text = PairingFile.model_validate(produced()).to_json_text()
    (directory / "pairing.json").write_text(text, encoding="utf-8")
    monkeypatch.setattr("llm_preserver.pairings.models.PAIRING_SCHEMA_VERSION", 1)

    with pytest.raises(PairingNewerError) as info:
        load_pairing(directory)

    message = str(info.value).lower()
    assert "newer" in message
    assert "corrupt" not in message


def test_the_version_pin_is_part_of_a_pairings_identity() -> None:
    from llm_preserver.pairings.models import PairingFile

    first = PairingFile.model_validate(produced())
    same_route = PairingFile.model_validate(
        {**produced(), "id": "2026-12-13-llama.cpp", "created_at": "2026-12-13T09:00:00Z"}
    )
    other_recipe = PairingFile.model_validate(
        {**produced(), "files": [produced_file(pin=OTHER_RECIPE_SHA)]}
    )

    assert same_route.content_key() == first.content_key()
    assert other_recipe.content_key() != first.content_key()
