"""Redacting secret lines from a result's output tails (spec 0035 criterion 8).

``llm_preserver.loadtest.redact.redact_tail(name, text) -> str`` runs the
``pair add`` secret scanner over a stdout or stderr tail and replaces
each physical line it flags with a redaction marker; a private-key
block is redacted from its BEGIN line to its matching END line. Every
other line is kept as it was. The marker is assumed to contain the word
``redacted`` (the spec names "a redaction marker", not its text).
``test_loadtest_result_write.py`` checks that the written result's
tails go through this.

Expected red: ``ModuleNotFoundError`` for the planned
``llm_preserver.loadtest.redact``.
"""

import pytest
from secret_shapes import PEM_LABELS, generic_value, leaked, pem_block, tokens

from llm_preserver.loadtest.redact import redact_tail

TOKENS = tokens()
BEFORE = "llama_model_load: loaded 291 tensors"
AFTER = "server listening on 127.0.0.1:8080"


def test_a_tail_with_no_secret_is_returned_unchanged() -> None:
    text = f"{BEFORE}\n--max-tokens 4096 --tokenizer gpt2\n\n{AFTER}\n"

    assert redact_tail("stdout", text) == text


@pytest.mark.parametrize(
    ("template", "value"),
    [
        ("using token {} for the hub", TOKENS["hf"]),
        ("Authorization: Bearer {}", generic_value(31)),
        ("export AWS_ACCESS_KEY_ID={}", TOKENS["aws-access-key"]),
        ("HF_TOKEN={}", generic_value(32)),
    ],
    ids=["hf-token", "bearer", "aws-key", "secret-named-key"],
)
def test_a_flagged_line_becomes_one_marker_line_and_the_rest_is_kept(
    template: str, value: str
) -> None:
    secret_line = template.format(value)

    redacted = redact_tail("stderr", f"{BEFORE}\n{secret_line}\n{AFTER}\n")

    lines = redacted.splitlines()
    assert len(lines) == 3, redacted
    assert (lines[0], lines[2]) == (BEFORE, AFTER)
    assert "redacted" in lines[1].lower(), lines[1]
    assert leaked(redacted, value) == []


@pytest.mark.parametrize("label", PEM_LABELS)
def test_a_private_key_block_is_redacted_from_begin_to_end(label: str) -> None:
    block = pem_block(label)

    redacted = redact_tail("stdout", f"{BEFORE}\n{block}\n{AFTER}\n")

    lines = redacted.splitlines()
    assert (lines[0], lines[-1]) == (BEFORE, AFTER)
    middle = "\n".join(lines[1:-1])
    assert middle.strip() and "redacted" in middle.lower(), redacted
    assert f"BEGIN {label}" not in redacted and f"END {label}" not in redacted
    for body_line in block.splitlines()[1:-1]:
        assert leaked(redacted, body_line) == [], body_line
