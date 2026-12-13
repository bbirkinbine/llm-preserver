# llm-preserver

Archives local LLMs for long-term offline use: pulls model weights
(GGUF quants, full Hugging Face snapshots) into a runtime-independent
local archive along with tokenizer/config files, licenses, model
cards, and SHA256 checksums — so "I downloaded it once" becomes
"I can still run this in two years." It also keeps the inference
engines' source, records which engine commit ran which model files,
and checks offline that a declared test script still answers,
recording the result as evidence.

> ## Status
>
> Published as a personal tool, not an actively
> maintained product. Issues and PRs are welcome but won't get fast
> turnaround. Pin a specific commit if you depend on a snapshot.

## Requirements

- Python 3.12+ and [`uv`](https://github.com/astral-sh/uv)
- Disk space for the model archive (models run tens to hundreds of GB;
  point the archive at a big disk or NAS)
- `git` 2.32 or newer, for the `sources` commands (engine source
  repos); nothing else needs it
- Optional: an inference runtime to run archived models
  (`ollama` and/or a `llama.cpp` build)
- Optional, for `pair test` only: Linux with
  [bubblewrap](https://github.com/containers/bubblewrap) (`bwrap`),
  which runs the test with the network denied

## Quick start

```bash
git clone https://github.com/bbirkinbine/llm-preserver.git
cd llm-preserver
uv sync                # install deps into a managed venv

uv run llm-preserver init ~/models   # create an archive
uv run llm-preserver discover 'qwen3 coder' ~/models   # know only a name? search hub + model tree, then pull
uv run llm-preserver pull unsloth/Qwen3-4B-GGUF ~/models --include '*Q4_K_M*'
uv run llm-preserver status ~/models # inventory: what's on the shelf
uv run llm-preserver show Qwen/Qwen3-4B ~/models   # one model's record
uv run llm-preserver verify ~/models # audit: every file present, every hash intact
uv run llm-preserver sources add https://github.com/ggml-org/llama.cpp ~/models   # keep the engine's source too
uv run llm-preserver pair add unsloth/Qwen3-4B-GGUF --engine https://github.com/ggml-org/llama.cpp \
  --commit <40-hex-sha> --file gguf/Qwen3-4B-Q4_K_M.gguf:primary ~/models   # record what ran it
uv run llm-preserver pair test unsloth/Qwen3-4B-GGUF/<pairing-id> --script ./test.sh \
  --prompt 'The capital of France is' --expect-contains Paris ~/models   # test it offline
```

- **`discover`** — covers the step before an exact repo id: searches
  the hub, walks the model tree (originals, quants, fine-tunes — hub
  facts only, the tool never ranks), and lands in the same pull flow.
  No browser needed.
- **`pull --plan`** — dry run: shows exactly what a pull would
  download (files, sizes, disk check, companion advisories) without
  moving a byte.
- **`pull --whole-repo`** — archives a repo's entire tree instead of
  selected files (the full-precision masters).
- **`pull --revision`** — pulls from a branch, tag, or commit instead
  of the default branch, for publishers who keep each quant on its own
  branch. The selector resolves to an immutable commit, and only that
  commit is downloaded and recorded.
- **`pull --progress`** — a plain-text progress line every 30 seconds
  and a closing summary, for agent-driven and piped pulls where a
  terminal progress bar cannot be read.
- **`pull --max-rate 20M`** (or `LLM_PRESERVER_MAX_RATE`) — caps a
  pull's download speed so it does not take the whole link; see
  "Capping download speed" in [`docs/cli.md`](docs/cli.md).
- **`verify`** — audits disk against the records: every recorded file
  present (*complete*), every SHA256 intact (*valid*). `--quick` skips
  hashing for a seconds-long structural check; the exit code makes it
  cron-friendly. `--staging` surfaces abandoned downloads an interrupted
  pull left behind (a hash-free `.staging/` scan).
- **`remove`** — the archive's one sanctioned deletion path: a whole
  model, or a `--include` pattern subset (a quant swap), with the
  record, files, and interrupted-pull staging kept consistent. Always
  previews before it deletes.
- **`sources`** — keeps each inference engine's git repo in the
  archive as a bare repo: `add` declares and fetches, `sync` refreshes
  without ever pruning, `pin` holds an exact commit and its submodule
  commits so upstream rewrites cannot remove them, `list` reports
  offline. Plain git over anonymous HTTPS; `--json` and `--plan` for
  agents. `verify` checks the repos (`git fsck`) and every pin.
- **`pair`** — records which engine commit ran which archived model
  files with which launch line: `add` checks every input, scans the
  launch line and note for pasted tokens, and writes an immutable
  pairing; `list` reads them back. `test` runs a declared script once
  with the network denied (Linux, under `bwrap`) and records the
  result beside the pairing: a pairing is `recorded` until a test
  passes, then `proven`. A model you made with `admit` is paired and
  tested the same way, under its `@NAMESPACE/NAME` id, with each file
  pinned by its SHA-256 and its version's recipe. `status` marks
  unpaired models and engines and shows each pairing's state, `remove`
  refuses paired files and paired versions, and `verify` checks every
  pairing. Upgrade every host that shares an archive before recording
  the first pairing of a produced version: a tool at 0.3.0 or earlier
  reads it as newer, so its `verify` exits 1 and its hub `remove`
  fails closed, but its `remove @NAMESPACE/NAME --version N` does not
  check pairings and would delete a paired version.
- **`admit`** — archives a model you made from archived ones (a quant,
  a merge, a fine-tune) as an immutable version of an
  `@NAMESPACE/NAME` id, with a recipe that pins every input by
  SHA-256, the tool commit, and the command. The tool never runs your
  quantizer or trainer; it checks the inputs, then copies, hashes,
  locks, and records the outputs. Each version also carries copies of
  its input models' license files, and `--store-aux` keeps a copy of
  an auxiliary input (an imatrix, a calibration set) that `--aux`
  would only record by hash. `status`, `show`, and `verify` read
  the versions, `pair` records and tests the engine that runs them,
  and `remove` refuses to delete a recipe's inputs. The
  first `admit` raises the archive marker to 4, so every host that
  uses the archive needs this release. From 0.5.0 every `admit` writes
  a recipe a 0.4.0 host reads as newer: its `verify` and `show` report
  the version as newer and its `remove` fails closed, but its `admit`
  of the same outputs again writes a duplicate version instead of
  failing. Upgrade every host that shares an archive to 0.5.0 before
  the first `admit` with it.
- **`views`** — makes runtimes able to run archived models *in place*:
  a disposable tree of symlinks and generated paperwork outside the
  archive, pointing into it (the archive stays read-only). Phase 1
  targets Ollama (best effort — Ollama has no supported external-store
  mode, and the command says so loudly).

### Using with Ollama

Two commands connect the archive to a local Ollama, one in each
direction:

- **Archive what you already run** — `discover --match-ollama
  <name[:tag]>` reads the model's SHA256 from Ollama's local store
  and checks which Hugging Face repos hold byte-identical GGUFs
  (same-named repos often carry different builds whose outputs
  diverge; the digest settles it). The last line of output is the
  exact `pull` command to paste:

  ```bash
  llm-preserver discover --match-ollama bge-m3:latest
  # ...
  # 1 byte-identical match — run this to archive it:
  #   gpustack/bge-m3-GGUF  —  181142 downloads · 2025-07-14
  #     llm-preserver pull gpustack/bge-m3-GGUF --include bge-m3-FP16.gguf
  ```

- **Run what you've archived** — `views --seed-store` builds a
  disposable Ollama-shaped store of symlinks pointing into the
  archive, so archived models `ollama list` and serve in place with
  zero bytes copied. The recommended day-to-day shape runs that view
  server alongside a normal Ollama install on a second port — the
  worked setup lives in [`docs/ollama-hybrid.md`](docs/ollama-hybrid.md).

Both are detailed in [`docs/cli.md`](docs/cli.md) (the
`discover --match-ollama` and `views` sections).

### Install the command on your PATH (optional, recommended)

`uv run` works only from the project directory. To run `llm-preserver`
from anywhere — which is also what the resume hint printed by
interrupted pulls assumes — install it once as a uv tool:

```bash
uv export --frozen --no-dev --no-emit-project --no-hashes -o /tmp/llm-preserver-constraints.txt   # from the project directory
uv tool install --editable . -c /tmp/llm-preserver-constraints.txt
llm-preserver status ~/models  # now works from any directory
```

`uv tool install` resolves dependencies fresh and ignores `uv.lock`,
so without `-c` two installs of the same commit can run different
Hugging Face and Xet clients (issue #85: the lock said hf-xet 1.6.0,
one install ran 1.8.0, a reinstall picked 1.8.2). Exporting the lock
as constraints installs exactly the locked versions; uv keeps the
constraints in the tool's receipt, so `uv tool upgrade` honors them
too. Every pull logs the client versions it ran with, and the record
keeps them per file.

`--editable` runs the live source tree, so pulling new commits needs
no reinstall. When `uv.lock` changes, re-run both commands with
`--reinstall` added to the second. `uv tool update-shell` wires up
PATH if the shim isn't found.

Full command reference — selection patterns, model grouping, roles,
re-pull/idempotency behavior, exit codes, gated-repo auth — in
[`docs/cli.md`](docs/cli.md).

Deciding *what* to pull for a given model —
why a quant alone is a one-way export, and what a backup you can
re-quantize or fine-tune from actually contains — is
[`docs/what-to-archive.md`](docs/what-to-archive.md).

## Repository layout

- `src/llm_preserver/` — the package (CLI + archive/manifest/download logic)
- `tests/` — pytest suite
- `docs/specs/` — design specs; `0000-product.md` is the product-level plan
- `docs/` — ADRs, runbooks, workflow docs

## Development

```bash
uv run pytest                 # tests
uv run ruff check .           # lint
uv run ruff format --check .  # format check
uv run mypy src/              # type-check
uv run pre-commit install     # wire the local gate (+ secret scan) to every commit
```

See [`AGENTS.md`](AGENTS.md) for the per-project agent contract (what
Claude Code should and shouldn't do in this repo) and
[`WORKFLOW.md`](WORKFLOW.md) for the spec-driven loop.
Hugging Face dependency updates use the qualification checklist in
[`docs/hf-client-maintenance.md`](docs/hf-client-maintenance.md).

## Acknowledgements

This project was developed with the assistance of AI tools.

## License

MIT — see [`LICENSE`](LICENSE).
