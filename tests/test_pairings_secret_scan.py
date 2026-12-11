"""The secret scan's rules (spec 0033 criterion 5).

API pinned here: ``llm_preserver.pairings.secret_scan.scan_text(input_name:
str, text: str) -> list[SecretFinding]``. Each finding has ``input``
(the ``input_name`` it was given) and ``line`` (1-based, the physical
line where the secret starts; for a PEM block, its BEGIN line). A
finding never holds the matched value, so neither its ``str()`` nor its
``repr()`` can leak it.

Rules (criterion 5, scope cut 2026-12-11): prefix-recognisable tokens
(the kinds in ``secret_shapes.tokens()``), RFC 7468 private-key blocks,
``Authorization: Bearer <value>``, and a secret-named key
(``HF_TOKEN``, ``API_KEY``, ``--api-key``, ``client_secret``,
``password``) whose value, after unquoting, is at least 16 characters of
``[A-Za-z0-9._~+/=-]``, mixes letters and digits, and is not a
``$VAR``/``${VAR}`` reference, in ``KEY=VALUE``, ``--flag=VALUE`` or
``--flag VALUE`` form. Backslash line continuations are joined and
adjacent quoted pieces unquoted before matching. Key names and shell
defaults are in ``test_pairings_secret_scan_keys.py``; how
``add_pairing`` wires the scan to each input lives in
``test_pairings_secret_refusal.py``.
"""

import pytest
from pairing_shapes import LAUNCH
from secret_shapes import PEM_LABELS, generic_value, leaked, pem_block, tokens

TOKENS = tokens()
HF = TOKENS["hf"]
AWS = TOKENS["aws-access-key"]
VALUE = generic_value()


def scan(text: str, name: str = "--launch") -> list:
    from llm_preserver.pairings.secret_scan import scan_text

    return list(scan_text(name, text))


def lines_of(findings: list) -> list[int]:
    return sorted(finding.line for finding in findings)


@pytest.mark.parametrize("kind", sorted(TOKENS))
def test_each_token_kind_is_found_on_its_line(kind: str) -> None:
    text = f"# route for the 2x GPU host\n./run --opt {TOKENS[kind]} --port 8080\n"

    findings = scan(text, name="--note")

    assert findings, f"{kind} was not detected"
    assert {(f.input, f.line) for f in findings} == {("--note", 2)}


@pytest.mark.parametrize("label", PEM_LABELS)
def test_a_private_key_block_is_found_at_its_begin_line(label: str) -> None:
    text = "# deploy notes\n" + pem_block(label) + "\nmore text\n"

    assert lines_of(scan(text)) == [2]


@pytest.mark.parametrize(
    "shell",
    [
        pytest.param("run --opt 'hf_'\"{rest}\"", id="single-then-double-quote"),
        pytest.param("run --opt \"hf_\"'{rest}'", id="double-then-single-quote"),
        pytest.param('run --opt hf_"{rest}"', id="bare-then-quoted"),
        pytest.param('export HF_TOKEN="hf_{rest}"', id="export-quoted"),
        pytest.param("HF_TOKEN=hf_{rest} ./llama-server", id="env-prefix"),
        pytest.param("docker run -e HF_TOKEN=hf_{rest} img", id="docker-env"),
        pytest.param("./server --hf-token=hf_{rest}", id="flag-equals"),
    ],
)
def test_a_token_split_by_quoting_or_env_syntax_is_still_found(shell: str) -> None:
    rest = HF.removeprefix("hf_")

    assert lines_of(scan(shell.format(rest=rest))) == [1]


def test_an_aws_key_split_across_quotes_is_found() -> None:
    text = "AWS_ACCESS_KEY_ID='" + AWS[:4] + "'\"" + AWS[4:] + '" ./sync.sh'

    assert lines_of(scan(text)) == [1]


@pytest.mark.parametrize(
    "text",
    [
        pytest.param("./server --opt hf_" + HF[3:13] + "\\\n" + HF[13:] + " -v", id="unquoted"),
        pytest.param('./server --opt "hf_' + HF[3:13] + "\\\n" + HF[13:] + '" -v', id="quoted"),
    ],
)
def test_a_token_split_by_a_line_continuation_is_found(text: str) -> None:
    findings = scan(text)

    assert findings
    assert {f.line for f in findings} <= {1, 2}


@pytest.mark.parametrize(
    "text",
    [
        pytest.param("export OPENROUTER_API_KEY={v}", id="export"),
        pytest.param("./llama-server --api-key={v} --port 8080", id="flag-equals"),
        pytest.param("DB_PASSWORD='{v}' ./run.sh", id="env-prefix-quoted"),
        pytest.param('client_secret = "{v}"', id="spaced-assignment"),
        pytest.param("SERVICE_TOKEN={a}'{b}'", id="split-across-quotes"),
        pytest.param("export SERVICE_TOKEN=\\\n{v}", id="continuation"),
        pytest.param('curl -H "Authorization: Bearer {v}" http://x', id="bearer"),
        pytest.param("curl -H 'authorization: bearer {v}' http://x", id="bearer-lowercase"),
        # llama-server spells it --api-key KEY: a flag's value after a space.
        pytest.param("./llama-server -m x.gguf --api-key {v} --port 8080", id="flag-space"),
    ],
)
def test_a_generic_secret_assignment_is_found(text: str) -> None:
    filled = text.format(v=VALUE, a=VALUE[:10], b=VALUE[10:])

    findings = scan(filled)

    assert findings, f"not detected: {text}"
    assert {f.line for f in findings} <= {1, 2}


@pytest.mark.parametrize(
    "text",
    [
        pytest.param("export HF_TOKEN=${HF_TOKEN}", id="braced-var"),
        pytest.param('export HF_TOKEN="$HF_TOKEN"', id="bare-var"),
        pytest.param("./llama-server --api-key=$LLAMA_API_KEY", id="flag-var"),
        pytest.param('curl -H "Authorization: Bearer $OPENAI_API_KEY" http://x', id="bearer-var"),
        pytest.param("password=hunter2", id="short-value"),
        pytest.param("token=abcdefghijklmnopqrstuvwx", id="letters-only"),
        pytest.param('secret = "YOUR_API_KEY_HERE"', id="placeholder"),
        pytest.param("--max-tokens=4096 --n-predict 512", id="token-count"),
        pytest.param("{{ eos_token }}", id="jinja-variable"),
        pytest.param('eos_token = "<|im_end|>"', id="jinja-assignment"),
        pytest.param(
            "{%- if add_generation_prompt %}{{ '<|im_start|>assistant\\n' }}{%- endif %}",
            id="jinja-block",
        ),
        pytest.param('  "eos_token": "<|im_end|>",', id="tokenizer-config-eos"),
        pytest.param('  "tokenizer_class": "PreTrainedTokenizerFast",', id="tokenizer-class"),
        pytest.param('  "model_max_length": 131072,', id="max-length"),
        pytest.param("contact the owner at someone@example.test", id="email-in-note"),
        pytest.param("--model-url https://example.test/acme/x.gguf", id="url-no-userinfo"),
        pytest.param(LAUNCH, id="shapes-launch-line"),
        # The key must BE a secret name (HF_TOKEN, api_key), not merely
        # contain one: tokenizer paths and token counts are ordinary.
        pytest.param("--tokenizer=/models/Qwen3-8B/tokenizer.json", id="tokenizer-path"),
        pytest.param("--tokenizer /models/Qwen3-8B/tokenizer.json", id="tokenizer-path-space"),
        pytest.param('  "chat_template_tokenizer": "Qwen3TokenizerV2b",', id="tokenizer-key"),
    ],
)
def test_ordinary_launch_and_template_text_is_not_flagged(text: str) -> None:
    assert scan(text) == []


def test_every_secret_in_a_text_is_reported_with_its_own_line() -> None:
    text = f"first {HF}\nplain\nplain\nexport DB_PASSWORD={VALUE}\n"

    assert lines_of(scan(text)) == [1, 4]


def test_a_finding_names_the_input_and_never_carries_the_value() -> None:
    findings = scan(f"x\nrun --opt {HF}\nexport DB_PASSWORD={VALUE}\n", name="launch.sh")

    assert {f.input for f in findings} == {"launch.sh"}
    for finding in findings:
        shown = f"{finding} {finding!r}"
        assert leaked(shown, HF) == []
        assert leaked(shown, VALUE) == []


def test_a_private_key_finding_never_carries_the_key_body() -> None:
    block = pem_block(PEM_LABELS[0])
    body_lines = block.splitlines()[1:-1]

    (finding,) = scan(block)

    shown = f"{finding} {finding!r}"
    assert [line for line in body_lines if line[:16] in shown] == []


# Synthetic, in the shape of a Qwen-family chat template: eos_token,
# message.role concatenation, tool-call JSON and generation prompt.
CHAT_TEMPLATE = r"""{%- if tools %}
    {{- '<|im_start|>system\n' }}
    {%- if messages[0].role == 'system' %}
        {{- messages[0].content + '\n\n' }}
    {%- endif %}
    {{- "# Tools\n\nYou may call one or more functions to assist with the user query.\n\n" }}
    {{- "You are provided with function signatures within <tools></tools> XML tags:\n<tools>" }}
    {%- for tool in tools %}
        {{- "\n" }}
        {{- tool | tojson }}
    {%- endfor %}
    {{- "\n</tools>\n\nFor each function call, return a json object with function name" }}
    {{- " and arguments within <tool_call></tool_call> XML tags:\n<tool_call>\n" }}
    {{- "{\"name\": <function-name>, \"arguments\": <args-json-object>}\n" }}
    {{- "</tool_call><|im_end|>\n" }}
{%- elif messages[0].role == 'system' %}
    {{- '<|im_start|>system\n' + messages[0].content + '<|im_end|>\n' }}
{%- endif %}
{%- set ns = namespace(multi_step_tool=true, last_query_index=messages|length - 1) %}
{%- for message in messages %}
    {%- if message.role == "user" or (message.role == "system" and not loop.first) %}
        {{- '<|im_start|>' + message.role + '\n' + message.content + '<|im_end|>' + '\n' }}
    {%- elif message.role == "assistant" %}
        {%- set reasoning_content = message.reasoning_content | default('') %}
        {{- '<|im_start|>' + message.role + '\n' + message.content }}
        {%- for tool_call in message.tool_calls | default([]) %}
            {{- '\n<tool_call>\n{"name": "' + tool_call.function.name + '", "arguments": ' }}
            {{- tool_call.function.arguments | tojson + '}\n</tool_call>' }}
        {%- endfor %}
        {{- '<|im_end|>\n' }}
    {%- elif message.role == "tool" %}
        {{- '<|im_start|>user\n<tool_response>\n' + message.content }}
        {{- '\n</tool_response><|im_end|>\n' }}
    {%- endif %}
{%- endfor %}
{%- if add_generation_prompt %}
    {{- '<|im_start|>assistant\n' }}
{%- else %}
    {{- eos_token }}
{%- endif %}
"""

# Synthetic, in the shape of a Qwen-family tokenizer_config.json.
TOKENIZER_CONFIG = """{
  "add_bos_token": false,
  "add_prefix_space": false,
  "added_tokens_decoder": {
    "151643": {
      "content": "<|endoftext|>",
      "lstrip": false,
      "normalized": false,
      "rstrip": false,
      "single_word": false,
      "special": true
    },
    "151644": {"content": "<|im_start|>", "lstrip": false, "special": true},
    "151645": {"content": "<|im_end|>", "lstrip": false, "special": true}
  },
  "additional_special_tokens": ["<|im_start|>", "<|im_end|>", "<|object_ref_start|>"],
  "bos_token": null,
  "chat_template": "{%- for message in messages %}{{- '<|im_start|>' + message.role }}",
  "clean_up_tokenization_spaces": false,
  "eos_token": "<|im_end|>",
  "errors": "replace",
  "extra_special_tokens": {},
  "model_max_length": 131072,
  "pad_token": "<|endoftext|>",
  "padding_side": "right",
  "split_special_tokens": false,
  "tokenizer_class": "Qwen2Tokenizer",
  "unk_token": null
}
"""


@pytest.mark.parametrize(
    "text",
    [
        pytest.param(CHAT_TEMPLATE, id="chat-template"),
        pytest.param(TOKENIZER_CONFIG, id="tokenizer-config"),
    ],
)
def test_a_realistic_chat_template_or_tokenizer_config_has_no_findings(text: str) -> None:
    assert scan(text, name="--note") == []
