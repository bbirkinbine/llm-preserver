# llm-preserver

A command-line tool that keeps local LLMs usable in the future, not
just downloaded today. It copies model files from Hugging Face into a
plain directory archive, records where every byte came from, keeps the
source of the engine that runs them, and tests offline that the two
still work together.

> ## Status
>
> A personal tool, published as is. I built it for the models and
> engines I use, and I run it through an AI agent. It is not a
> maintained product: issues and PRs are welcome but won't get fast
> turnaround, and the archive format still changes between releases.
> Pin a specific commit if you depend on it.

## Why it exists

Downloading a model is easy. Knowing later that you still have every
file it needs, that none has changed, and which engine build loads it
is the part that goes wrong. This tool keeps the evidence:

- **Proof that it loads.** `pair test` runs your test script against an
  archived model and an archived engine commit with the network denied,
  and records the result.
- **Which engine ran which files.** `pair add` records the engine
  commit, the model files, and the launch line. `sources` keeps that
  engine's git repo inside the archive, pinned to the commit.
- **Where your own models came from.** `admit` files a quant, merge, or
  fine-tune you made, with a recipe that traces it back to files the
  hub published. `show` walks that chain.
- **Every byte checked.** Each downloaded file is hashed, and checked
  against the hub's declared hash where the hub declares one, before it
  enters the archive. `verify` re-checks all of it later, offline.

## What it does not do

- It does not run or serve models, and it does not arrange files for a
  runtime. Whoever builds a runtime (in practice an AI agent) copies
  model files out of the archive, or links to them, as that engine
  needs. The pairing records what to build and what to load.
- It does not choose for you. Every pull names an exact repo you
  picked; the tool never ranks, recommends, or pulls on its own.
- It does not back up a host. Drivers, CUDA, and system packages are
  reinstalled by whoever rebuilds.

## What is in an archive

One directory, on a big disk or a NAS path. Plain files, no database:

| Part | What it holds |
| --- | --- |
| Models | One directory per hub repo: the weights, tokenizer and config files, model card, license, a record of each file's SHA-256 and source commit |
| Engine sources | A bare git clone of each engine, with the commits you depend on pinned |
| Pairings | Which engine commit ran which model files, the launch line, and each offline test result |
| Your own models | `@NAMESPACE/NAME` versions, each with its recipe and copies of its inputs' licenses |

The layout is documented in
[`docs/data-structures.md`](docs/data-structures.md), so the archive
stays readable without this tool.

## Install the command on your PATH

You need Python 3.12 or newer, [`uv`](https://github.com/astral-sh/uv),
and `git` 2.32 or newer. `pair test` also needs Linux with
[bubblewrap](https://github.com/containers/bubblewrap) (`bwrap`).

```bash
git clone https://github.com/bbirkinbine/llm-preserver.git
cd llm-preserver
uv export --frozen --no-dev --no-emit-project --no-hashes -o /tmp/llm-preserver-constraints.txt
uv tool install --editable . -c /tmp/llm-preserver-constraints.txt
```

That puts `llm-preserver` on your PATH with the exact dependency
versions in `uv.lock`. Without `-c`, `uv tool install` resolves fresh
and two installs of one commit can run different Hugging Face clients.
After pulling new commits, re-run both commands with `--reinstall`
added to the second if `uv.lock` changed. To try it without
installing, run `uv sync` and prefix commands with `uv run`.

## Use it

Set the archive once; every command then finds it:

```bash
export LLM_PRESERVER_ARCHIVE=~/models
llm-preserver init ~/models
```

Archive a model and check it:

```bash
llm-preserver pull unsloth/Qwen3-4B-GGUF --include '*Q4_K_M*' --plan   # preview: files, sizes, disk check
llm-preserver pull unsloth/Qwen3-4B-GGUF --include '*Q4_K_M*'          # the same pull, for real
llm-preserver verify --repo unsloth/Qwen3-4B-GGUF                      # every file present, every hash intact
```

Keep the engine and prove the pair works:

```bash
llm-preserver sources add https://github.com/ggml-org/llama.cpp
llm-preserver pair add unsloth/Qwen3-4B-GGUF \
  --engine https://github.com/ggml-org/llama.cpp --commit <40-hex-sha> \
  --file gguf/Qwen3-4B-Q4_K_M.gguf:primary
llm-preserver pair test unsloth/Qwen3-4B-GGUF/<pairing-id> --script ./test.sh \
  --prompt 'The capital of France is' --expect-contains Paris          # Linux only
```

A pairing starts as `recorded`. A passing `pair test` makes it
`proven`.

## Commands

| Command | What it does |
| --- | --- |
| `init` | Create an archive |
| `discover <name>` | Search the hub by name and pick a repo, interactively |
| `pull <repo>` | Fetch an exact repo's files; `--plan` previews, `--whole-repo` takes everything |
| `status` | List what the archive holds |
| `show <id>` | One model's record, or a model you made with its lineage |
| `verify` | Re-check every file and hash, offline |
| `remove <repo>` | The only supported way to delete; previews first |
| `sources` | Keep engine git repos and pin commits |
| `pair add`, `pair test` | Record what ran a model, then prove it offline |
| `admit` | File a model you made, with its recipe |
| `migrate` | Convert an archive from an older layout |

`llm-preserver <command> --help` gives exact syntax.
[`docs/cli.md`](docs/cli.md) explains behavior and exit codes.

Never delete or move files inside an archive by hand. Use `remove`.

## Using it with an AI agent

This is how the tool is meant to be used. Commands preview with
`--plan`, never hang on a prompt, report one fault domain per exit
code, and `status`, `show`, `verify`, `sources`, `pair`, and `admit`
return one JSON object with `--json` that lists the next command to run.

[`docs/agents.md`](docs/agents.md) has an instruction block to paste
into your agent, the exit code table, and a table of which commands
are safe to run unattended. The short version for the human: approve
the `pull --plan` output before a pull, approve the `remove` preview
before a delete, and let the agent do the rest.

## Several machines, one archive

When hosts share an archive, upgrade all of them before the first use
of a feature that changes the archive format. An older tool refuses a
newer archive with "upgrade llm-preserver". The cases are listed in
[`docs/cli.md`](docs/cli.md#upgrading-hosts-that-share-an-archive).

## Documentation

Using the tool:

- [`docs/cli.md`](docs/cli.md): every command, its behavior, and its
  exit codes.
- [`docs/agents.md`](docs/agents.md): running the tool through an AI
  agent.
- [`docs/json-output.md`](docs/json-output.md): the `--json` fields of
  `status`, `show`, and `verify`.
- [`docs/what-to-archive.md`](docs/what-to-archive.md): why a quant
  alone is a one-way export, and what to keep with it.
- [`docs/quant-names.md`](docs/quant-names.md): reading GGUF quant
  names such as `Q4_K_M`.
- [`docs/data-structures.md`](docs/data-structures.md): the on-disk
  layout and version numbers.

How it is built:

- [`docs/specs/`](docs/specs/): one spec per feature;
  [`0000-product.md`](docs/specs/0000-product.md) is the product plan.
- [`docs/adr/`](docs/adr/): architecture decisions.
- [`docs/hf-client-maintenance.md`](docs/hf-client-maintenance.md):
  qualifying a Hugging Face client update before it is locked.
- [`AGENTS.md`](AGENTS.md) and [`WORKFLOW.md`](WORKFLOW.md): the rules
  and loop the coding agents follow in this repo. The remaining files
  under `docs/` support that workflow.

## Development

```bash
uv sync                       # install into a managed venv
uv run pytest                 # tests
uv run ruff check .           # lint
uv run ruff format --check .  # format check
uv run mypy src/              # type-check
uv run pre-commit install     # wire the local gate and secret scan to every commit
```

## Acknowledgements

This project was developed with the assistance of AI tools.

## License

MIT. See [`LICENSE`](LICENSE).
