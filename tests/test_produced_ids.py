"""The ``@NAMESPACE/NAME`` id class and its version directories (spec 0036 2, 12).

API pinned here (``llm_preserver.produced.ids``): ``ProducedId.parse(text)``
returns an id with ``namespace``, ``name`` and ``str()`` of
``@NAMESPACE/NAME``, or raises ``ValueError`` naming the id rule (a
letter or digit, then letters, digits, ``.``, ``_``, ``-``, which is
``ID_COMPONENT_RE``). ``existing_versions(root, produced_id)`` lists the
version numbers present under ``models/@NAMESPACE/NAME/`` (directories
named ``v[1-9][0-9]*``), ascending. ``staging_leaf(root, produced_id)``
is ``.staging/@NAMESPACE/NAME``. The exit-2 refusal through ``admit``
is pinned in ``test_admit_checks.py``.

Expected red (test-first): ``llm_preserver.produced`` does not exist
(ModuleNotFoundError naming the planned module).
"""

from pathlib import Path

import pytest


def parse(text: str) -> object:
    from llm_preserver.produced.ids import ProducedId

    return ProducedId.parse(text)


@pytest.mark.parametrize(
    ("text", "namespace", "name"),
    [
        ("@acme/tiny-chat-q4", "acme", "tiny-chat-q4"),
        ("@Acme.Labs/Tiny_Chat.v2-Q4_K_M", "Acme.Labs", "Tiny_Chat.v2-Q4_K_M"),
        ("@9/x", "9", "x"),
    ],
)
def test_a_well_formed_id_parses_into_namespace_and_name(
    text: str, namespace: str, name: str
) -> None:
    produced = parse(text)

    assert (produced.namespace, produced.name) == (namespace, name)  # type: ignore[attr-defined]
    assert str(produced) == text


@pytest.mark.parametrize(
    "text",
    [
        "acme/tiny-chat",  # a hub id: no leading @
        "@acme",  # no name
        "@/tiny-chat",
        "@acme/",
        "@acme/tiny/chat",  # three parts
        "@@acme/tiny-chat",
        "@.acme/tiny-chat",  # a component must start with a letter or digit
        "@acme/-tiny",
        "@acme/..",
        "@acme/tiny chat",
        "@acme/tiny\nchat",
        "@acme/tiny\x07",
        "",
    ],
)
def test_an_id_outside_the_rule_is_refused_naming_the_rule(text: str) -> None:
    with pytest.raises(ValueError) as info:
        parse(text)

    message = str(info.value).lower()
    assert "letter" in message, message
    assert "digit" in message, message


def test_existing_versions_lists_version_directories_in_order(tmp_path: Path) -> None:
    from llm_preserver.produced.ids import existing_versions

    home = tmp_path / "models" / "@acme" / "tiny-chat-q4"
    for name in ("v1", "v3", "v10"):
        (home / name).mkdir(parents=True)

    assert existing_versions(tmp_path, parse("@acme/tiny-chat-q4")) == [1, 3, 10]


@pytest.mark.parametrize("stray", ["v0", "v01", "vx", "V2", "v2-old", "notes"])
def test_entries_not_named_like_a_version_are_not_versions(tmp_path: Path, stray: str) -> None:
    from llm_preserver.produced.ids import existing_versions

    home = tmp_path / "models" / "@acme" / "tiny-chat-q4"
    (home / "v1").mkdir(parents=True)
    (home / stray).mkdir()
    (home / "v7").write_bytes(b"a file, not a version directory")

    assert existing_versions(tmp_path, parse("@acme/tiny-chat-q4")) == [1]


def test_an_id_with_no_directory_has_no_versions(tmp_path: Path) -> None:
    from llm_preserver.produced.ids import existing_versions

    assert existing_versions(tmp_path, parse("@acme/tiny-chat-q4")) == []


def test_a_version_is_staged_under_the_ids_own_staging_leaf(tmp_path: Path) -> None:
    from llm_preserver.produced.ids import staging_leaf

    assert staging_leaf(tmp_path, parse("@acme/tiny-chat-q4")) == (
        tmp_path / ".staging" / "@acme" / "tiny-chat-q4"
    )
