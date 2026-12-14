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

## How it fits together

- **The archive** — one directory (a big disk or a NAS path) made by
  `init`. Each model keeps a record, a SHA-256 per file, and the model
  card and license its repo ships.
- **Getting models** — `discover` finds a repo by name interactively;
  `pull` fetches an exact repo id, and `pull --plan` previews it.
- **Checking** — `status` (inventory), `show` (one model's record, or a
  model you made with its lineage back to the hub files),
  `verify` (every file present, every SHA-256 intact; offline).
- **Deleting** — `remove` is the only sanctioned way to delete from the
  archive; it previews first. Never delete archive files by hand.
- **Engine source** — `sources` keeps each inference engine's git repo
  in the archive and pins exact commits.
- **Pairings** — `pair add` records which engine commit ran which model
  files; `pair test` runs a script offline (Linux) and turns `recorded`
  into `proven`.
- **Your own models** — `admit` files a quant, merge, or fine-tune you
  made as `@NAMESPACE/NAME` `v<N>`, with a recipe pinning its inputs,
  copies of their license files, and (`--store-aux`) aux inputs such as
  an imatrix.
- **Runtime views** — `views` lets a runtime (Ollama, best effort) serve
  archived models in place through symlinks outside the archive.

## Typical workflow

1. `init ~/models` once; export `LLM_PRESERVER_ARCHIVE=~/models`.
2. Find the exact repo id (`discover '<name>'`, or you know it), then
   preview: `pull <repo> --include '<pattern>' --plan`.
3. Run the same `pull` without `--plan`.
4. `verify --repo <repo>` to confirm every file and hash.
5. `sources add <engine URL>` to keep the engine's source.
6. `pair add <repo> --engine <URL> --commit <sha> --file <path>:primary`
   to record what ran it.
7. `pair test <repo>/<pairing-id> --script ./test.sh ...` to prove it
   offline (Linux only).

For a model you make yourself: run your tool, then `admit
@NAMESPACE/NAME ... --plan`, the same `admit` without `--plan`, and
steps 6 and 7 with the `@NAMESPACE/NAME` id.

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
uv run llm-preserver show unsloth/Qwen3-4B-GGUF ~/models   # one model's record
uv run llm-preserver verify ~/models # audit: every file present, every hash intact
uv run llm-preserver sources add https://github.com/ggml-org/llama.cpp ~/models   # keep the engine's source too
uv run llm-preserver pair add unsloth/Qwen3-4B-GGUF --engine https://github.com/ggml-org/llama.cpp \
  --commit <40-hex-sha> --file gguf/Qwen3-4B-Q4_K_M.gguf:primary ~/models   # record what ran it
uv run llm-preserver pair test unsloth/Qwen3-4B-GGUF/<pairing-id> --script ./test.sh \
  --prompt 'The capital of France is' --expect-contains Paris ~/models   # test it offline
```

Flags worth knowing early: `pull --plan` (files, sizes, disk check,
and companion advisories, no bytes moved); `pull --whole-repo` (the
whole tree, for full-precision masters); `pull --revision` (a branch,
tag, or commit, resolved to one immutable commit); `pull --progress`
(a plain-text line every 30 seconds, for agents and pipes);
`pull --max-rate 20M` (cap the download speed); `verify --quick`
(no hashing, seconds long); `verify --staging` (abandoned downloads).
Every command, flag, and exit code is in [`docs/cli.md`](docs/cli.md).

## Sharing an archive between machines

**Every host that shares an archive upgrades before the first use of a
feature that changes the archive format.** An older tool reads a newer
format as newer and stops or fails closed, except where noted:

- **Marker 3** — any archive this release creates, or an older one
  once a `sources` command writes to it. `v0.1.0` refuses every
  command on it.
- **Marker 4, from the first `admit`** (0.3.0). `v0.2.x` and earlier
  refuse every command on it, reads included.
- **The first pairing of a produced version** (0.4.0) writes
  `pairing.json` schema 2. On a 0.3.0 host `verify` exits 1 and a hub
  `remove` fails closed, but `remove @NAMESPACE/NAME --version N`
  does not check pairings and would delete a paired version.
- **Every `admit` from 0.5.0** writes recipe schema 2. A 0.4.0 host
  reports the version as newer in `verify` and `show`, and its
  `remove` fails closed while one is in the archive (removing that
  version itself excepted). Its `admit` into
  an id that already holds a 0.5.0 version does not fail closed:
  repeating the same admission writes a duplicate version.
- **`admit --store-aux` from 0.5.1** stores copies under
  `recipe/auxiliary/` (0.5.0 used `recipe/aux/`, which an SMB share
  lists under a mangled name). Each release reports the other's
  stored copies as drift, so upgrade every host to 0.5.1 or later
  before the next `admit --store-aux`.

Details: [`docs/cli.md`](docs/cli.md) (the marker under `init`,
"Where a pairing lives", "Upgrade every host before the first admit
with 0.5.0") and [`docs/data-structures.md`](docs/data-structures.md)
("Version numbers and how the tool reacts").

## Using with Ollama

Two commands connect the archive to a local Ollama, one in each
direction:

- **Archive what you already run** — `discover --match-ollama
  <name[:tag]>` reads the model's SHA256 from Ollama's local store and
  checks which Hugging Face repos hold byte-identical GGUFs. The last
  line of output is the exact `pull` command to paste:

  ```bash
  llm-preserver discover --match-ollama bge-m3:latest
  # ...
  # 1 byte-identical match — run this to archive it:
  #   gpustack/bge-m3-GGUF  —  181142 downloads · 2025-07-14
  #     llm-preserver pull gpustack/bge-m3-GGUF --include bge-m3-FP16.gguf
  ```

- **Run what you've archived** — `views --seed-store` builds a
  disposable Ollama-shaped store of symlinks into the archive, so
  archived models `ollama list` and serve in place with zero bytes
  copied. The worked setup, a view server on a second port beside a
  normal Ollama install, is [`docs/ollama-hybrid.md`](docs/ollama-hybrid.md).

## Using it with an AI agent

[`docs/agents.md`](docs/agents.md) has a copy-paste instruction block,
worked task prompts, and a table of which commands are safe
unattended. In short: preview with `pull --plan` and approve the files
and size; real pulls run with `--yes --progress`; `sources`, `pair`,
and `admit` take `--json` and list follow-up commands in `next`; and
nothing is deleted except through `remove`, after you approve its
preview.

## Install the command on your PATH (optional, recommended)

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
Hugging Face and Xet clients (issue #85). Exporting the lock as
constraints installs exactly the locked versions, and `uv tool upgrade`
honors them too. `--editable` runs the live source tree, so pulling new
commits needs no reinstall; when `uv.lock` changes, re-run both
commands with `--reinstall` added to the second. `uv tool update-shell`
wires up PATH if the shim isn't found.

## Documentation

Using the tool:

- [`docs/cli.md`](docs/cli.md) — the command reference: behavior,
  idempotency, exit codes, `--json`.
- [`docs/agents.md`](docs/agents.md) — driving the tool through an AI
  agent.
- [`docs/what-to-archive.md`](docs/what-to-archive.md) — why a quant
  alone is a one-way export, and what a backup you can re-quantize or
  fine-tune from contains.
- [`docs/quant-names.md`](docs/quant-names.md) — reading GGUF quant
  names (`Q4_K_M`, `UD-IQ4_XS`, `BF16`).
- [`docs/ollama-hybrid.md`](docs/ollama-hybrid.md) — serving archived
  models beside a normal Ollama install.
- [`docs/data-structures.md`](docs/data-structures.md) — the on-disk
  layout, records, and version numbers.

Developing the repo: [`AGENTS.md`](AGENTS.md) (the agent contract),
[`WORKFLOW.md`](WORKFLOW.md) (the spec-driven loop),
[`docs/specs/`](docs/specs/) (feature specs; `0000-product.md` is the
product plan), [`docs/adr/`](docs/adr/) (architecture decisions),
[`docs/session-notes.md`](docs/session-notes.md),
[`docs/agent-handoff.md`](docs/agent-handoff.md),
[`docs/hf-client-maintenance.md`](docs/hf-client-maintenance.md)
(qualifying Hugging Face client updates), and the scaffold docs
[`docs/project-types.md`](docs/project-types.md),
[`docs/workflow-diagram.md`](docs/workflow-diagram.md),
[`docs/codex-cli.md`](docs/codex-cli.md), and
[`docs/pi-agent.md`](docs/pi-agent.md).

## Repository layout

- `src/llm_preserver/` — the package (CLI + archive/manifest/download logic)
- `tests/` — pytest suite
- `docs/specs/` — design specs; `0000-product.md` is the product-level plan
- `docs/` — user docs, ADRs, runbooks, workflow docs

## Development

```bash
uv run pytest                 # tests
uv run ruff check .           # lint
uv run ruff format --check .  # format check
uv run mypy src/              # type-check
uv run pre-commit install     # wire the local gate (+ secret scan) to every commit
```

## Acknowledgements

This project was developed with the assistance of AI tools.

## License

MIT — see [`LICENSE`](LICENSE).
