"""Spec 0028 criterion 9: composed ``pull`` commands replay ``--max-rate``.

Every composer (spec 0007 resume hint, spec 0020 doc-refresh line,
spec 0027 replace line, and the shared ``_compose_pull_command``) takes
a ``max_rate`` keyword carrying the cap's canonical text. With it, the
command carries ``--max-rate <text>`` as one adjacent pair; without it,
the command is the one composed today. Each with/without pair is a
differential: removing the pair from the capped command must give the
uncapped command exactly, so the flag adds nothing else and an absence
check never stands alone.
"""

from pathlib import Path

import pytest
from max_rate_cli_shapes import RATE_TEXT, command_of, rate_pair_at, without_rate_pair

from llm_preserver.cli.resume_hint import (
    _compose_pull_command,
    compose_doc_refresh_hint,
    compose_replace_hint,
    compose_resume_hint,
)

REPO_ID = "bartowski/tiny-chat-GGUF"
ROOT = Path("/archive")
SHAPE = {"include": ["*Q4_K_M*"], "roles": ["chat"], "hf_logging": True, "progress": True}


def composers():
    return [
        pytest.param(lambda **kw: compose_resume_hint(REPO_ID, ROOT, **kw), id="resume"),
        pytest.param(lambda **kw: compose_doc_refresh_hint(REPO_ID, ROOT, **kw), id="doc-refresh"),
        pytest.param(
            lambda **kw: compose_replace_hint(REPO_ID, ROOT, hub_path="chat.jinja", **kw),
            id="replace",
        ),
    ]


@pytest.mark.parametrize("compose", composers())
def test_a_capped_composer_carries_the_rate_as_one_adjacent_pair(compose):
    line = compose(max_rate=RATE_TEXT, **SHAPE)

    assert line is not None
    argv = command_of(line)
    at = rate_pair_at(argv)
    assert at is not None, argv
    assert argv[at + 1] == RATE_TEXT
    assert argv.count("--max-rate") == 1


@pytest.mark.parametrize("compose", composers())
def test_the_rate_pair_is_the_only_difference_from_the_uncapped_command(compose):
    capped = compose(max_rate=RATE_TEXT, **SHAPE)
    uncapped = compose(**SHAPE)

    assert capped is not None and uncapped is not None
    assert without_rate_pair(command_of(capped)) == command_of(uncapped)
    assert capped.split(": ", 1)[0] == uncapped.split(": ", 1)[0]  # same lead-in


@pytest.mark.parametrize("compose", composers())
def test_an_explicit_none_rate_composes_the_uncapped_command(compose):
    assert compose(max_rate=None, **SHAPE) == compose(**SHAPE)


def test_the_shared_command_builder_takes_the_rate_too():
    capped = _compose_pull_command(REPO_ID, ROOT, include=["*Q4*"], max_rate=RATE_TEXT)
    uncapped = _compose_pull_command(REPO_ID, ROOT, include=["*Q4*"])

    assert capped is not None and uncapped is not None
    assert without_rate_pair(command_of(f"x: {capped}")) == command_of(f"x: {uncapped}")


def test_a_decimal_rate_survives_quoting_verbatim():
    line = compose_resume_hint(REPO_ID, ROOT, include=["*Q4*"], max_rate="1.5G")

    assert line is not None
    argv = command_of(line)
    at = rate_pair_at(argv)
    assert at is not None
    assert argv[at + 1] == "1.5G"
