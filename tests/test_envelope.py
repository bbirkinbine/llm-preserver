"""The ADR 0005 result envelope (spec 0031 criterion 5).

One ``CommandResult`` per command run; ``to_json()`` is the ``--json``
rendering. Pinned here once, at the lowest level: the envelope's field
set, the exit-code -> ``fault_domain`` table, ``next`` as argv plus a
pasteable shell string, and that no rendering carries URL userinfo
(ADR 0005 rule 9). The CLI wiring tests check that every ``sources``
command emits this envelope; they do not repeat these cases.

Fault-domain names (plan read-back): the lowercase, hyphenated Domain
column of ``docs/cli.md``'s exit-code table, ``success`` on exit 0.

Expected red (test-first): ``llm_preserver.envelope`` does not exist
(ModuleNotFoundError naming the planned module).
"""

import json

import pytest

ENVELOPE_FIELDS = {"schema", "ok", "exit_code", "fault_domain", "message", "data", "next"}
USERINFO_URL = "https://alice:s3cret-token@github.com/acme/engine"


def make_result(**overrides: object) -> object:
    from llm_preserver.envelope import CommandResult

    fields: dict[str, object] = {
        "schema": "llm-preserver.sources.add/1",
        "exit_code": 0,
        "message": "added https://github.com/acme/engine",
        "data": {"url": "https://github.com/acme/engine", "changed": True},
    }
    fields.update(overrides)
    return CommandResult(**fields)


def envelope_of(result: object) -> dict[str, object]:
    rendered = result.to_json()  # type: ignore[attr-defined]
    loaded: dict[str, object] = json.loads(rendered)
    return loaded


def test_envelope_carries_exactly_the_adr_0005_fields() -> None:
    envelope = envelope_of(make_result())

    assert set(envelope) == ENVELOPE_FIELDS
    assert envelope["schema"] == "llm-preserver.sources.add/1"
    assert envelope["ok"] is True
    assert envelope["exit_code"] == 0
    assert envelope["message"] == "added https://github.com/acme/engine"
    assert envelope["data"] == {"url": "https://github.com/acme/engine", "changed": True}
    assert envelope["next"] == []


def test_the_json_rendering_is_a_single_document_with_no_ansi() -> None:
    # One JSON document on stdout and nothing else (ADR 0005 rule 2);
    # json.loads refuses trailing data, so a second document fails here.
    rendered = make_result(message="done").to_json()  # type: ignore[attr-defined]

    assert "\x1b" not in rendered
    assert json.loads(rendered)["message"] == "done"


@pytest.mark.parametrize(
    ("exit_code", "domain"),
    [
        (0, "success"),
        (1, "archive-usage"),
        (2, "user-input"),
        (3, "local-environment"),
        (4, "hub-side"),
        (5, "integrity"),
        (130, "interrupted"),
        (129, "terminated"),
        (143, "terminated"),
    ],
)
def test_fault_domain_maps_one_to_one_onto_the_exit_code_table(exit_code: int, domain: str) -> None:
    envelope = envelope_of(make_result(exit_code=exit_code))

    assert envelope["fault_domain"] == domain
    assert envelope["exit_code"] == exit_code
    assert envelope["ok"] is (exit_code == 0)


def test_next_carries_argv_and_a_pasteable_shell_string() -> None:
    from llm_preserver.envelope import NextCommand

    argv = ["llm-preserver", "sources", "sync", "/srv/my archive"]
    result = make_result(
        exit_code=4,
        next=[NextCommand(argv=argv, why="retry the fetch")],
    )

    (step,) = envelope_of(result)["next"]  # type: ignore[misc]

    assert step["argv"] == argv
    # shlex quoting: the space-bearing path survives a paste.
    assert step["shell"] == "llm-preserver sources sync '/srv/my archive'"
    assert step["why"] == "retry the fetch"


def test_next_shell_string_carries_no_terminal_control_characters() -> None:
    from llm_preserver.envelope import NextCommand

    hostile = "/srv/arch\x1b[31mive"
    step = NextCommand(argv=["llm-preserver", "sources", "list", hostile], why="x")

    assert "\x1b" not in step.shell


def test_no_rendering_carries_url_userinfo() -> None:
    from llm_preserver.envelope import NextCommand

    result = make_result(
        exit_code=2,
        message=f"refusing {USERINFO_URL}",
        data={"url": USERINFO_URL, "nested": [{"url": USERINFO_URL}]},
        next=[NextCommand(argv=["llm-preserver", "sources", "add", USERINFO_URL], why="retry")],
    )

    rendered = result.to_json()  # type: ignore[attr-defined]

    assert "s3cret-token" not in rendered
    assert "alice" not in rendered
    # Redaction keeps the rest of the URL: the human still learns which repo.
    assert "github.com/acme/engine" in rendered
