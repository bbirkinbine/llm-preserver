"""The typed, pinned cross-link of ADR 0004 rule 12 (spec 0031 criterion 7).

A ``Reference`` carries its own ``ref_version``, a ``kind``, the target
id, an immutable pin, and the target's ``schema_version`` when the link
was made. Spec 0031 defines only the ``commit`` kind (target = source
URL, pin = full 40-hex SHA); ``model-file``, ``pairing`` and ``produced``
arrive with the specs that first use them, so they are refused here.

Expected red (test-first): ``llm_preserver.references`` does not exist
(ModuleNotFoundError naming the planned module).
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


@pytest.mark.parametrize("kind", ["model-file", "pairing", "produced", "release-asset", "tag"])
def test_kinds_later_specs_define_are_refused_for_now(kind: str) -> None:
    with pytest.raises(ValidationError):
        commit_reference(kind=kind)
