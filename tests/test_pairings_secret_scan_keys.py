"""Secret-named keys and the values the scan reads for them (spec 0033 criterion 5).

Pinned here, through ``scan_text(input_name, text)``:

* a ``$VAR`` or ``${VAR}`` reference is never a value, under any
  secret name, and a short value is not a secret;
* after a secret-named flag, another flag or a ``$VAR`` is not its
  value (a list item such as ``"--api-key",`` is not ``--flag VALUE``);
* a shell default (``${VAR:-value}``, ``:=``, ``:+``, ``-``) holding a
  literal is a value; ``${VAR}`` and ``${VAR:-}`` are not;
* a camelCase key (``clientSecret``) is a secret name.

Prefix rules and the general assignment forms live in
``test_pairings_secret_scan.py``.
"""

import pytest
from secret_shapes import generic_value

VALUE = generic_value()
MODEL_NAME = "Qwen3-30B-A3B-Instruct-2507"
"""Long and mixed like a secret, but the value of an ordinary flag."""


def scan(text: str) -> list:
    from llm_preserver.pairings.secret_scan import scan_text

    return list(scan_text("--launch", text))


def lines_of(text: str) -> list[int]:
    return sorted(finding.line for finding in scan(text))


@pytest.mark.parametrize(
    "text",
    [
        pytest.param("password=" + "short7!", id="seven-chars"),
        pytest.param("password=$DB_PASSWORD", id="bare-var"),
        pytest.param("password=${DB_PASSWORD}", id="braced-var"),
        pytest.param('DB_PASS="$DB_PASS"', id="db-pass-var"),
    ],
)
def test_a_password_key_ignores_short_values_and_variable_references(text: str) -> None:
    assert scan(text) == []


@pytest.mark.parametrize(
    "text",
    [
        pytest.param('command: ["--api-key", "$VLLM_API_KEY"]', id="exec-var"),
        pytest.param(
            f'command: ["--api-key", "--served-model-name", "{MODEL_NAME}"]', id="exec-next-flag"
        ),
        pytest.param("    command:\n      - --api-key\n      - $VLLM_API_KEY\n", id="yaml-var"),
        pytest.param(
            f"    command:\n      - --api-key\n      - --served-model-name\n      - {MODEL_NAME}\n",
            id="yaml-next-flag",
        ),
        pytest.param(
            f'command: ["--served-model-name", "{MODEL_NAME}", "--port", "8000"]',
            id="exec-ordinary-flag",
        ),
    ],
)
def test_a_variable_or_another_flag_after_a_secret_flag_is_not_a_value(text: str) -> None:
    assert scan(text) == []


@pytest.mark.parametrize(
    "text",
    [
        pytest.param(f"VLLM_API_KEY=${{VLLM_API_KEY:-{VALUE}}}", id="colon-dash"),
        pytest.param(f"VLLM_API_KEY=${{VLLM_API_KEY:={VALUE}}}", id="colon-equals"),
        pytest.param(f"VLLM_API_KEY=${{VLLM_API_KEY:+{VALUE}}}", id="colon-plus"),
        pytest.param(f"VLLM_API_KEY=${{VLLM_API_KEY-{VALUE}}}", id="dash"),
        pytest.param(f"./llama-server --api-key ${{LLAMA_API_KEY:-{VALUE}}}", id="flag-space"),
        pytest.param(f'./llama-server --api-key="${{LLAMA_API_KEY:-{VALUE}}}"', id="flag-equals"),
    ],
)
def test_a_literal_default_inside_a_variable_reference_is_a_value(text: str) -> None:
    assert lines_of(text) == [1]


@pytest.mark.parametrize(
    "text",
    [
        pytest.param("VLLM_API_KEY=${VLLM_API_KEY}", id="braced"),
        pytest.param("VLLM_API_KEY=${VLLM_API_KEY:-}", id="empty-default"),
        pytest.param("./llama-server --api-key ${LLAMA_API_KEY:-}", id="flag-empty-default"),
    ],
)
def test_a_variable_reference_without_a_literal_default_is_not_a_value(text: str) -> None:
    assert scan(text) == []


@pytest.mark.parametrize(
    "text",
    [
        pytest.param(f'const clientSecret = "{VALUE}";', id="clientSecret"),
    ],
)
def test_a_camel_case_secret_name_is_a_secret_name(text: str) -> None:
    assert lines_of(text) == [1]
