"""The typed, pinned cross-link of ADR 0004 rule 12 (spec 0031 criterion 7).

A ``Reference`` carries its own ``ref_version``, a ``kind``, the target
id, an immutable pin, and the target's ``schema_version`` when the link
was made. Spec 0031 defines the ``commit`` kind (target = source URL,
pin = full 40-hex SHA). Spec 0033 adds ``model-file`` (criterion 2, plan
read-back): target ``<owner>/<repo>/<path>`` (model id parts hold no
``/``, so it splits unambiguously), pin = the lowercase 64-hex SHA-256
the model's record holds, ``target_schema_version`` = the record's
``record_schema_version``. Spec 0036 adds ``produced`` (criterion 3,
ADR 0004 rule 12's table): target ``@NAMESPACE/NAME/v<N>`` (one admitted
version), pin = the lowercase 64-hex SHA-256 of that version's recipe;
and a ``model-file`` target may name a file of a produced version,
``@NAMESPACE/NAME/v<N>/PATH``. ``split_model_file_target`` stays
hub-only. ``pairing`` still arrives with the spec that first uses it.

Expected red (spec 0036 pass 3): ``produced`` is refused by the
``kind`` Literal, and an ``@`` model-file target by the hub-only split
(behavior-level ``ValidationError`` where a valid reference is expected).
"""

import pytest
from pydantic import ValidationError

TARGET = "https://github.com/ggml-org/ggml"
SHA = "0123456789abcdef0123456789abcdef01234567"


def commit_reference(**overrides: object) -> object:
    from llm_preserver.references import Reference

    fields: dict[str, object] = {
        "kind": "commit",
        "target": TARGET,
        "pin": SHA,
        "target_schema_version": 1,
    }
    fields.update(overrides)
    return Reference.model_validate(fields)


def test_a_commit_reference_serializes_every_rule_12_field() -> None:
    dumped = commit_reference().model_dump(mode="json")  # type: ignore[attr-defined]

    assert set(dumped) == {"ref_version", "kind", "target", "pin", "target_schema_version"}
    assert dumped["kind"] == "commit"
    assert dumped["target"] == TARGET
    assert dumped["pin"] == SHA
    assert dumped["target_schema_version"] == 1
    # Its own version, so the link format can change without the target's.
    assert isinstance(dumped["ref_version"], int)
    assert dumped["ref_version"] >= 1


def test_a_commit_pin_is_stored_lowercase() -> None:
    reference = commit_reference(pin=SHA.upper())

    assert reference.pin == SHA  # type: ignore[attr-defined]


@pytest.mark.parametrize(
    "pin",
    [
        SHA[:12],  # abbreviated
        SHA + "0",  # too long
        "g" * 40,  # not hex
        "main",  # a branch name, not an immutable pin
        "",
    ],
)
def test_a_commit_pin_must_be_a_full_40_hex_sha(pin: str) -> None:
    with pytest.raises(ValidationError):
        commit_reference(pin=pin)


@pytest.mark.parametrize("kind", ["pairing", "release-asset", "tag"])
def test_kinds_later_specs_define_are_refused_for_now(kind: str) -> None:
    with pytest.raises(ValidationError):
        commit_reference(kind=kind)


FILE_TARGET = "acme/tiny-chat/gguf/tiny-chat-Q4_K_M.gguf"
SHA256 = "0123456789abcdef" * 4


def model_file_reference(**overrides: object) -> object:
    from llm_preserver.references import Reference

    fields: dict[str, object] = {
        "kind": "model-file",
        "target": FILE_TARGET,
        "pin": SHA256,
        "target_schema_version": 6,
    }
    fields.update(overrides)
    return Reference.model_validate(fields)


def test_a_model_file_reference_keeps_the_rule_12_field_set() -> None:
    dumped = model_file_reference().model_dump(mode="json")  # type: ignore[attr-defined]

    # The same five fields as ``commit``: no ``path`` field, so a spec-0031
    # tool (``extra="forbid"``) can still read every ``sources.json``.
    assert dumped == {
        "ref_version": 1,
        "kind": "model-file",
        "target": FILE_TARGET,
        "pin": SHA256,
        "target_schema_version": 6,
    }


def test_a_model_file_pin_is_stored_lowercase() -> None:
    reference = model_file_reference(pin=SHA256.upper())

    assert reference.pin == SHA256  # type: ignore[attr-defined]


@pytest.mark.parametrize(
    "pin",
    [
        SHA,  # a 40-hex commit SHA is not a file's SHA-256
        SHA256[:-1],
        SHA256 + "0",
        "g" * 64,
        "",
    ],
)
def test_a_model_file_pin_must_be_a_64_hex_sha256(pin: str) -> None:
    with pytest.raises(ValidationError):
        model_file_reference(pin=pin)


@pytest.mark.parametrize(
    "target",
    [
        "acme/tiny-chat",  # a model id with no file path
        "tiny-chat-Q4_K_M.gguf",
        "acme//gguf/x.gguf",  # an empty repo segment
        "/acme/tiny-chat/x.gguf",
        "",
    ],
)
def test_a_model_file_target_must_be_owner_repo_and_path(target: str) -> None:
    with pytest.raises(ValidationError):
        model_file_reference(target=target)


def test_a_commit_reference_refuses_a_sha256_pin() -> None:
    with pytest.raises(ValidationError):
        commit_reference(pin=SHA256)


VERSION_TARGET = "@acme/tiny-chat-q4/v1"
PRODUCED_FILE = f"{VERSION_TARGET}/gguf/tiny-chat-mine-Q4_K_M.gguf"


def produced_reference(**overrides: object) -> object:
    from llm_preserver.references import Reference

    fields: dict[str, object] = {
        "kind": "produced",
        "target": VERSION_TARGET,
        "pin": SHA256,
        "target_schema_version": 1,
    }
    fields.update(overrides)
    return Reference.model_validate(fields)


def test_a_produced_reference_names_a_version_and_pins_its_recipe_sha256() -> None:
    dumped = produced_reference(pin=SHA256.upper()).model_dump(mode="json")  # type: ignore[attr-defined]

    assert dumped == {
        "ref_version": 1,
        "kind": "produced",
        "target": VERSION_TARGET,
        "pin": SHA256,
        "target_schema_version": 1,
    }


@pytest.mark.parametrize(
    "fields",
    [
        {"pin": SHA},  # a commit SHA is not a recipe's SHA-256
        {"pin": "g" * 64},
        {"target": "@acme/tiny-chat-q4"},  # no version
        {"target": "acme/tiny-chat-q4/v1"},  # a hub id is not a produced one
        {"target": "@acme/tiny-chat-q4/v0"},
        {"target": "@acme/tiny-chat-q4/v01"},
        {"target": PRODUCED_FILE},  # a file of the version, not the version
    ],
)
def test_a_produced_reference_needs_a_version_target_and_a_sha256_pin(
    fields: dict[str, object],
) -> None:
    produced_reference()  # the valid shape is accepted: the refusal is about ``fields``

    with pytest.raises(ValidationError):
        produced_reference(**fields)


def test_a_model_file_target_may_name_a_file_of_a_produced_version() -> None:
    reference = model_file_reference(target=PRODUCED_FILE, target_schema_version=7)

    assert reference.target == PRODUCED_FILE  # type: ignore[attr-defined]


@pytest.mark.parametrize(
    "target",
    [
        "@acme/tiny-chat-q4/gguf/x.gguf",  # no version directory
        VERSION_TARGET,  # a version with no file path
        f"{VERSION_TARGET}/../v2/gguf/x.gguf",
        "@acme/tiny-chat-q4/v0/gguf/x.gguf",
    ],
)
def test_a_produced_model_file_target_needs_a_version_and_a_relative_path(target: str) -> None:
    model_file_reference(target=PRODUCED_FILE)  # the valid shape is accepted

    with pytest.raises(ValidationError):
        model_file_reference(target=target)


def test_split_model_file_target_stays_hub_only() -> None:
    from llm_preserver.references import split_model_file_target

    assert split_model_file_target(FILE_TARGET) == ("acme/tiny-chat", "gguf/tiny-chat-Q4_K_M.gguf")
    with pytest.raises(ValueError):
        split_model_file_target(PRODUCED_FILE)
