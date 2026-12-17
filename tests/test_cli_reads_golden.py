"""Existing archives read unchanged: golden ``status`` / ``show`` / ``verify`` (spec 0040).

Criterion 6. Spec 0040 removes ``views`` and ``discover --match-ollama``
and changes no archive format, so the three read commands must print
the same text for the same archive before and after. The expected text
below was captured from the tree before the removal (2026-12-17) and is
pinned literally. These tests pass on arrival; that is the point, not a
missing red.

One fixture archive, built from the existing shapes with no network:
the pairings shelf (two hub models with real payload, two ``file://``
engine sources fetched with real local git), one produced version
admitted from the hub Q4 file, and one pairing of the hub model on the
engine.

Only what differs between runs is replaced with a placeholder: the
tmp directory, today's date (the pairing id and the sources' sync
date), the engine commit, the recipe digest (it covers the tool URL,
which holds the tmp path), and the engine sources' on-disk size (git
decides the pack size). Everything else, column spacing included, is
compared as printed.

Stdout alone is compared, ``click.unstyle``d; nothing is counted
through ``combined_output``.
"""

import re
from pathlib import Path

import click
import pytest
from pairing_shapes import MODEL_ID, Shelf, pair, request
from produced_shapes import PRODUCED_ID, admit_version, produced_shelf
from typer.testing import CliRunner

from llm_preserver.cli import app

STATUS = """\
model                  formats  roles      size  completeness  pairing
acme/tiny-chat         gguf     chat       45 B  ok            <DATE>-llama.cpp recorded
other/tiny-chat-GGUF   gguf     chat       29 B  ok            unpaired
@acme/tiny-chat-q4 v1  gguf     (no role)  22 B  ok            unpaired

engine sources:
  file://<TMP>/upstreams/example.test/ggml-org/llama.cpp.git  <SIZE>  synced <DATE>  1 pin   1 pairing
  file://<TMP>/upstreams/example.test/acme/gpu-helper.git  <SIZE>  synced <DATE>  0 pins  unpaired
"""  # noqa: E501

SHOW_HUB_MODEL = """\
# tiny-chat

- Hub id: acme/tiny-chat
- Roles: chat
- Capabilities: unknown
- Pipeline tag: unknown
- License: apache-2.0
- Parameters: 1B
- Context length: 4096
- Notes: unknown

## Artifact: gguf

- Quantization: unknown
- Source repo: https://huggingface.co/acme/tiny-chat
- Revision (commit): aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa
- Download date: 2026-07-09
- Runtime tested: unknown
- Provenance: hashed-locally

| File | SHA256 | Size (bytes) | Source | Provenance | Revision | Transport |
| --- | --- | --- | --- | --- | --- | --- |
| gguf/tiny-chat-Q4_K_M.gguf | 9fa955f54621c4502362b2f2b0103a938af9bd811f1f3f50ef7a68c86199a09e | 15 | original | unknown | unknown | unknown |
| gguf/mmproj-tiny-chat-f16.gguf | 579b8ff83e119554f2d3682cd343dde6f998402710560c72273dce3bebff0366 | 15 | original | unknown | unknown | unknown |
| other/tiny-chat-GGUF/gguf/tiny-chat-Q8_0.gguf | 73f44d934e6345348c9205af98edcf8e55dc1ee1312b97039bc20c0134359b73 | 15 | original | unknown | unknown | unknown |

Pairings referencing this model:
- acme/tiny-chat/<DATE>-llama.cpp  recorded
  last test: none
  engine: file://<TMP>/upstreams/example.test/ggml-org/llama.cpp.git @ <ENGINE_SHA>
  primary: gguf/tiny-chat-Q4_K_M.gguf
"""  # noqa: E501

SHOW_PRODUCED = """\
# @acme/tiny-chat-q4

## v1
  recipe sha256: <RECIPE_SHA256>
  inputs:
    acme/tiny-chat/gguf/tiny-chat-Q4_K_M.gguf  sha256 9fa955f54621c4502362b2f2b0103a938af9bd811f1f3f50ef7a68c86199a09e
  tool: file://<TMP>/upstreams/example.test/ggml-org/llama.cpp.git @ <ENGINE_SHA>
  command: ./llama-quantize --imatrix imatrix.dat "$IN" "$OUT"  Q4_K_M
  configs: none
  auxiliary inputs: none
  reproducible: unknown
  input licenses:
    acme/tiny-chat: apache-2.0
  lineage:
    @acme/tiny-chat-q4 v1
      acme/tiny-chat  gguf/tiny-chat-Q4_K_M.gguf  not hub-verified (unknown)
  lineage: complete, but 1 root file(s) are not hub-verified
  (checked from records and sizes; run verify --repo on each id above to re-hash)
  files:
    gguf/tiny-chat-mine-Q4_K_M.gguf  22 B  sha256 90a218334b556bcda479a853652f6d2b1330cf518998479989311a787bcce6df
  pairings: none
"""  # noqa: E501

VERIFY = """\
acme/tiny-chat  valid
  manifest regenerated: the sidecar on disk did not match this record, so 'sha256sum -c' would have failed until now
other/tiny-chat-GGUF  valid
  manifest regenerated: the sidecar on disk did not match this record, so 'sha256sum -c' would have failed until now
2 models: 2 valid
1 produced version(s): 1 intact
@acme/tiny-chat-q4 v1  intact
source file://<TMP>/upstreams/example.test/ggml-org/llama.cpp.git  intact (1 pin(s))
source file://<TMP>/upstreams/example.test/acme/gpu-helper.git  intact (0 pin(s))
2 source(s): 2 intact
1 pairing(s): 1 intact
pairing acme/tiny-chat <DATE>-llama.cpp  intact
"""  # noqa: E501

_DATE = r"\d{4}-\d{2}-\d{2}"


@pytest.fixture
def arch(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Shelf:
    """A hub model, a produced version, two engine sources and one pairing."""
    monkeypatch.delenv("LLM_PRESERVER_ARCHIVE", raising=False)
    built = produced_shelf(tmp_path)
    admit_version(built, tmp_path)
    pair(built.root, request(built))
    return built


def normalized(text: str, arch: Shelf, tmp_path: Path) -> str:
    """``text`` with the per-run values replaced (module docstring)."""
    for base in {str(tmp_path), str(tmp_path.resolve())}:
        text = text.replace(base, "<TMP>")
    text = text.replace(arch.engine_sha, "<ENGINE_SHA>")
    text = re.sub(r"recipe sha256: [0-9a-f]{64}", "recipe sha256: <RECIPE_SHA256>", text)
    text = re.sub(rf"{_DATE}(-llama\.cpp)", r"<DATE>\1", text)
    # Source rows are padded to the longest URL and size; the size is
    # git's, so its column is collapsed to two spaces either side.
    text = re.sub(rf"\s+[\d.]+ (?:B|KiB|MiB)\s+synced {_DATE}", "  <SIZE>  synced <DATE>", text)
    return "\n".join(line.rstrip() for line in text.splitlines()) + "\n"


@pytest.mark.parametrize(
    ("argv", "expected"),
    [
        (("status",), STATUS),
        (("show", MODEL_ID), SHOW_HUB_MODEL),
        (("show", PRODUCED_ID), SHOW_PRODUCED),
        (("verify",), VERIFY),
    ],
    ids=["status", "show-hub-model", "show-produced", "verify"],
)
def test_read_commands_print_the_pre_removal_text_and_exit_zero(
    arch: Shelf, tmp_path: Path, argv: tuple[str, ...], expected: str
) -> None:
    result = CliRunner().invoke(app, [*argv, str(arch.root)])

    stdout = normalized(click.unstyle(result.stdout), arch, tmp_path)
    assert result.exit_code == 0, stdout
    assert stdout == expected
