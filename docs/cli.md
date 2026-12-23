# CLI usage

What each `llm-preserver` command does, how it behaves when re-run or
interrupted, and what its exit codes mean. For exact syntax, `--help`
on any command is generated from the code and always current:

```bash
llm-preserver --help        # -h works everywhere too
llm-preserver pull -h
```

Running the tool through an AI agent? Start with
[`agents.md`](agents.md); it is shorter and links back here.

## Commands at a glance

| Command | What it does | Section |
| --- | --- | --- |
| `init` | Create an archive | [init](#init--create-an-archive) |
| `discover` | Find a repo by name, interactively, then pull it | [discover](#discover--find-a-model-by-name-and-pull-it) |
| `pull` | Fetch an exact repo's files | [pull](#pull--download-files-from-a-hugging-face-repo), [`--plan`](#pull---plan--dry-run-verify-then-run), [`--whole-repo`](#pull---whole-repo--archive-a-whole-repo-full-snapshot) |
| `status` | List what the archive holds | [status](#status--inventory-table) |
| `show` | One model's record, a model you made, or a source's pins | [show](#show--one-models-record-one-produced-id-or-one-sources-pins) |
| `verify` | Re-check every file and hash, offline | [verify](#verify--audit-the-archive-against-its-records) |
| `remove` | Delete a model or some of its files; previews first | [remove](#remove--delete-a-model-or-some-of-its-files-from-the-archive) |
| `sources` | Keep engine git repos and pin commits | [sources](#sources--archive-engine-source-repos) |
| `pair` | Record which engine commit ran which files; `pair test` proves it offline | [pair](#pair--record-which-engine-commit-ran-which-model-files) |
| `admit` | File a model you made, with its recipe | [admit](#admit--archive-a-model-you-made-with-its-recipe) |
| `migrate` | Convert an archive from an older layout | [migrate](#migrate--convert-an-archive-to-one-directory-per-source-repo) |

Every command exits with the same codes: 0 success, 1 archive or
usage, 2 user input, 3 local environment, 4 hub or git server,
5 integrity, 130 interrupted. Each section lists the causes for its
command; [`agents.md`](agents.md#exit-codes) has the one-page table.

Two top-level options come from the CLI framework (Typer):
`--install-completion` wires shell tab-completion into the current
shell, and `--show-completion` prints that script for manual setup.

Examples below are written `uv run llm-preserver ...`, which works
from a clone without installing. With the command on your PATH, drop
`uv run`.

## Environment variables

Everything is optional — every path can be given explicitly — but a
configured shell makes most commands zero-argument. The first two are
read by `llm-preserver`; the last is read by the Hugging Face client:

| Variable | Read by | Purpose |
| --- | --- | --- |
| `LLM_PRESERVER_ARCHIVE` | llm-preserver | Default archive root; the trailing path argument on every command falls back to it. Explicit path wins. |
| `LLM_PRESERVER_MAX_RATE` | llm-preserver | Download cap for `pull` and `discover`, in the same form as `--max-rate` (e.g. `20M`). An explicit `--max-rate` wins; an empty value counts as unset; an invalid value is refused at exit 2. See "Capping download speed" below. |
| `HF_HUB_DISABLE_XET=1` | huggingface_hub | Forces the Hugging Face client onto plain HTTP for the whole pull, Xet off. Files over the client's 50 GB plain-HTTP limit then cannot be fetched (exit 2, naming the variable). Pulls record such files as transport `http`, and a hash mismatch is not retried. See "Hash mismatches and the plain-HTTP retry" below. |

A one-time setup for the daily loop:

```bash
# ~/.zshrc
export LLM_PRESERVER_ARCHIVE=~/models
```

## init — create an archive

```bash
uv run llm-preserver init ~/models
```

Creates the archive skeleton at the given path: a marker file
(`archive.json`, carrying the archive schema version) and the
`models/` tree. Idempotent — re-running against an existing archive is
a no-op. Every other command takes this path as its *last* argument
and refuses to operate on a directory that is not an initialized
archive.

The path argument on every command falls back to the
`LLM_PRESERVER_ARCHIVE` environment variable, so a one-archive setup
can export it once (e.g. in `~/.zshrc`) and omit the path everywhere:

```bash
export LLM_PRESERVER_ARCHIVE=~/models
uv run llm-preserver status            # no path needed
uv run llm-preserver pull unsloth/Qwen3.6-27B-MTP-GGUF --include '*Q8_0*'
```

An explicit path always overrides the variable (useful for a second
archive). There is no config file — the archive directory itself is
the only state. When the variable isn't set, `init` prints the exact
`export` line for the archive it just created.

**Archive versions and older tools.** A new archive's marker is
`{"schema_version": 3, "min_reader_version": 2}`. The two numbers gate
different things. A command that **writes** (`pull`, `discover`,
`remove`, `migrate`, `init` on an existing archive, `sources add` /
`sync` / `pin`, `pair add`, `pair test`, `admit`) refuses an archive whose `schema_version` is newer than
the tool understands. A command that only **reads** (`status`, `show`,
`verify`, `sources list`, `pair list`) refuses only when `min_reader_version`
is newer. So a later release can add structures to the archive and this
release can still inspect it, as long as that release keeps
`min_reader_version` within reach. An existing marker-2 archive stays at
2 until a `sources` command first writes `sources/`, which raises it to
3. Tools released before marker 3 (`v0.1.0` and earlier) refuse every
command on a marker-3 archive; `v0.1.0` remains the tool for a marker-2
archive. The first [`admit`](#admit--archive-a-model-you-made-with-its-recipe)
raises the marker to `{"schema_version": 4, "min_reader_version": 4}`:
tools released before it (`v0.2.x` and earlier) then refuse every
command, reads included, because they would misread the `@`
directories that hold produced versions. Every host that uses the
archive upgrades. An archive with no produced versions stays at 3.

`sources/sources.json` and each `pairing.json` follow the same rule
(spec 0034). Each may carry a `min_reader_version`; without one it
equals the file's `schema_version`. A file newer than the tool but
within its `min_reader_version` is read, and the fields the tool does
not know are ignored, so `status`, `show`, `sources list`, `pair
list`, `verify`, and `remove`'s paired-file check work on it. A newer
`sources.json` is never rewritten by an older tool: `sources add`,
`sync` (including `--plan`), `pin`, and `pair add` refuse it at exit 1
and ask for an upgrade, because a rewrite would drop the fields the
tool does not know. A file whose `min_reader_version` is newer than
the tool is refused, or reported as newer, as before. Tools released
before spec 0034 do not know this rule: they refuse any `sources.json`
at `schema_version` 2, which the first `sources` write after upgrading
produces, so every machine that uses the archive upgrades once.
Details: [`data-structures.md`](data-structures.md) →
"Version numbers and how the tool reacts".

The archive layout and record schema are described in
[`data-structures.md`](data-structures.md).

## Choosing what to pull

If you're used to `ollama pull`, note what it does silently: picks a
quantization for you (typically Q4_K_M) and discards the license,
model card, and source linkage. This tool asks you to make that one
choice explicitly, because the answer is part of what gets preserved.
The map:

- **Original repo** (`Qwen/Qwen3.6-27B`) — the
  full-precision weights, roughly 2GB per billion parameters. Archive
  these when the model matters enough to keep its source of truth;
  they are not what desktop runtimes load.
- **Quant repo** (`unsloth/Qwen3.6-27B-MTP-GGUF`) — runnable compressed
  conversions of an original. A quant repo holds many files; pull
  *one* that fits your hardware, never all of them.
- **Quant label** — the size/quality dial, encoded in the filename.
  `Q4_K_M` is the common default (what Ollama usually picks);
  `Q5`/`Q6`/`Q8_0` trade more memory for quality. A file's size on
  disk approximates what it needs in RAM/VRAM, plus headroom for
  context. [`quant-names.md`](quant-names.md) decodes the names
  (k-quants vs i-quants, `_M`/`_XL`, `UD-`) and their speed trade-offs.

When unsure, run `pull <repo-id>` with no `--include`: the file
listing with sizes *is* the decision aid.

**Archiving for a goal.** What a model needs in the archive depends
on what you want to still be able to do with it later:

| Goal | Archive this | How |
| --- | --- | --- |
| Run it locally | one quant that fits your hardware | `pull <quant-repo> --include '*Q4_K_M*'` |
| Re-make any quant later, offline | the repo's bf16/f16 GGUF plus its `*imatrix*` file | `pull <quant-repo> --include '*bf16*,*imatrix*'` |
| Fine-tune it later | the model's own full-precision safetensors | `pull <original-repo> --whole-repo` |

The three compose: a quant for today, bf16+imatrix for quant
independence, the safetensors master for training. The
full-precision-master advisory names the exact `--whole-repo`
command whenever a quant pull leaves the third row uncovered.

[`what-to-archive.md`](what-to-archive.md) walks the same three rows
end to end with a real model — why a quant is a one-way export, how to
check which models on your shelf have a full-precision source, and the
`llama.cpp` commands that turn one into any other quant offline.

## pull — download files from a Hugging Face repo

Running example: `unsloth/Qwen3.6-27B-MTP-GGUF`, a real quant repo
holding ~25 GGUF quantizations of Qwen3.6-27B plus vision projectors
(`mmproj-*.gguf`).

```bash
# interactive: lists the repo's files with sizes, prompts for patterns
uv run llm-preserver pull unsloth/Qwen3.6-27B-MTP-GGUF ~/models

# 8-bit (~29GB — needs a large-memory machine):
uv run llm-preserver pull unsloth/Qwen3.6-27B-MTP-GGUF ~/models --include '*Q8_0*'
# → lands in models/unsloth/Qwen3.6-27B-MTP-GGUF/ (the repo id you
#   typed), then downloads Qwen3.6-27B-Q8_0.gguf

# later, add the 4-bit for a 24GB GPU — merges into the same model
# directory and record; already-archived files are skipped:
uv run llm-preserver pull unsloth/Qwen3.6-27B-MTP-GGUF ~/models --include '*Q4_K_M*'

# multimodal models: pull a vision projector alongside the weights
uv run llm-preserver pull unsloth/Qwen3.6-27B-MTP-GGUF ~/models \
    --include '*Q8_0*' --include 'mmproj-F16*'
```

The trailing archive path is optional whenever `LLM_PRESERVER_ARCHIVE`
is set (see the init section) — with the variable exported, every
example above works with the path omitted entirely.

`REPO_ID` is an exact hub repo id (`namespace/repo`) — the tool never
resolves fuzzy names. A value that is not a valid hub repo id — an
Ollama `name:tag` reference (`qwen3-vl:30b-a3b-instruct`) pasted in by
habit is the common case — is rejected with a one-line error and
exit 2, not a stack trace; search the hub by name with the `discover`
command to find the exact id. When the rejected value is
Ollama-shaped, the error adds the recovery command: an Ollama
`name:tag` points at `discover <name>`, and
Ollama's `hf.co/<org>/<repo>[:<quant>]` pull syntax gets its exact
mechanical translation (`pull <org>/<repo>`, the quant shown as an
`--include` hint). Detection lives in the error path only — no id is
ever rewritten or auto-corrected, and the exit code stays 2. A
produced id (`@NAMESPACE/NAME`) is refused at exit 2 before any hub
call: it names a model the owner made, which enters the archive with
[`admit`](#admit--archive-a-model-you-made-with-its-recipe), never
`pull`. The pull downloads the selected files plus the
repo's README/model card and LICENSE, records a SHA256 for every file,
pins the resolved commit hash, and writes the model record
(`model-record.json` + rendered `MODEL-RECORD.md`). Archived payload
files are made read-only and covered by a per-model
`manifest-sha256.txt`.

Weights land at `<format>/<filename>`; documentation files (README /
model card / LICENSE / use-policy) land under
`<format>/docs/<source-repo>/` (e.g.
`gguf/docs/unsloth--Qwen3.6-27B-MTP-GGUF/README.md`), so
docs from two source repos of the same format can never collide.

Options:

- `--include PATTERN` — fnmatch file selection; repeatable, patterns
  union. Case-sensitive. A selection that matches no weight/artifact
  files is an error, not a docs-only pull.
- `--whole-repo` — full snapshot: download the named repo's whole
  tree (see the dedicated section below). The scope is that one repo —
  it never crosses repos (an advisory names the follow-up pull when a
  related repo matters). Mutually exclusive with `--include`.
- `--revision REF` — pull from a branch, tag, or full commit SHA
  instead of the repo's default branch. The tool resolves it to an
  immutable commit before listing or downloading anything, and records
  only that commit. See "Pulling a branch, tag, or pinned commit"
  below. Composes with every other option.
- `--base-model OWNER/REPO` — record this repo's lineage: the model it
  derives from. Affects the **record only** — never where the files
  land. Use it when the repo's card declares no base, or declares one
  you can see is stale. The record notes who made the claim
  (`base_model_source`: the card, you, or a migration), so a lineage
  line can always be audited back to its source. `status` groups the
  shelf by it and `show` reads it both directions.

  > `--model` is **gone** (ADR 0003). It used to name the directory a
  > pull landed in; a pull now lands in the directory named by the repo
  > id you type, so there is nothing left to choose. Passing it exits 2
  > with the replacement command. The half of its job worth keeping —
  > asserting lineage — is `--base-model`.
- `--role ROLE` — assign a curator role (`chat`, `coding`,
  `embedding`, `reranker`, `multimodal`, `diffusion`, `video`, `image`)
  at pull time; repeatable.
  Without it the model is archived role-less and shows under
  "(no role)" in `status` until you assign one.
- `--refresh-docs` — replace documentation files whose upstream
  content changed. The archived copy is **kept**, not discarded
  (spec 0027): it is renamed in place to
  `<name>.superseded-YYYY-MM-DD` (UTC date), stays locked, and stays
  in the record and manifest as a superseded copy, and the new version
  is downloaded, hashed, locked and recorded beside it. Applies to doc
  paths only. A changed *weight* is always a hard stop, flag or no
  flag. You are not expected to reach for this pre-emptively: the stop
  that needs it prints the full command with the flag already in it
  (see "A changed documentation file hands you the command that
  resolves it" below).
- `--replace PATTERN` — replace a changed file that is neither a
  weight nor a doc (a chat template, `generation_config.json`, a
  tokenizer config). Repeatable, and uses the `--include` pattern
  language, matched against **hub** paths (`chat_template.jinja`, not
  `hf-snapshot/chat_template.jinja`). Only matching files are
  replaced, and the old copy is kept under a dated name exactly as with
  `--refresh-docs`. Weights are never replaced: `--replace '*'` means
  "every changed file that is not a weight". The weight list covers
  `.gguf`, `.safetensors`, `.bin`, `.pt`, `.pth`, `.onnx`,
  `.onnx_data`, `.h5`, `.msgpack`, `.ckpt`, `.ot`, `.llamafile`,
  `.ggml`, `.keras`, `.pdparams`, `.tflite`, `.mlmodel`, `.nemo`,
  `.npz` and `.engine`. It also covers split shapes of GGUF and
  safetensors files (`model.gguf-split-a`, `model.gguf.part1of2`,
  `model.safetensors.part1`). `.pkl` is deliberately not on it,
  because tokenizers ship pickles too. The same list decides when a
  selection "covers every weight file" and needs confirming. A pattern that
  matches nothing in the selection exits 2, because that is a typo. A
  pattern that matches only unchanged files replaces nothing. As with
  `--refresh-docs`, the stop that needs it prints the command (see "A
  changed file hands you the command that resolves it" below).
- `--plan` — dry run: print what the pull would do, then exit without
  downloading or writing (see the dedicated section below).
- `--yes` — auto-accept the size confirmation (the "pull N of M files
  (X to download)…?" prompt, asked on every pull mode). There is no
  longer a grouping confirm to skip: the destination is a pure function
  of the repo id you typed.
- `--verbose` — per-file progress, resolved commit, staging paths,
  and underlying client detail on failures.
- `--hf-logging` — surface the Hugging Face client's own transfer
  telemetry live: stall timeouts, retries, backoff waits, rate-limit
  pauses. This is the client's telemetry passed through verbatim
  (`--verbose` remains this tool's own diagnostics; the two compose).
  One activation line prints at startup; after that, a healthy
  transfer is silent — the vendor's info tier only speaks when
  something stalls or retries, so a quiet run is good news, not a
  broken flag.
  No environment variables needed — though if you exported your own
  `RUST_LOG` filter, it wins over the flag and the tool prints one
  note saying so (an accidentally empty `RUST_LOG` would otherwise
  silence the Xet layer with no explanation). Pinned to info level; the
  client's debug tier (which logs request URLs) is deliberately not
  reachable by any flag. Telemetry lines can still name hub hosts and
  repo ids — skim before pasting output into a public issue.
- `--progress` — print one plain-text progress line every 30 seconds
  while bytes move (done of total, rate, time left, the file in
  flight), and one summary line when the pull finishes. Lines go to
  stderr through the tool's logger, beside the `downloading n of m`
  lines, with no carriage returns or terminal control codes, so they
  read the same in a log file, a pipe, or an agent transcript. With the
  flag the tool hands the Hugging Face client a progress bar that draws
  nothing, so the client never draws a bar of its own and these lines
  are the only progress output, on a terminal or off one. It is opt-in:
  without it, `pull` prints exactly what it printed before the flag
  existed. See "Agent-driven pulls (`--progress`)" below for the line
  format.
- `--max-rate <rate>` — cap the pull's download speed, e.g. `20M` for
  20 MiB/s; also read from `LLM_PRESERVER_MAX_RATE`. Off by default.
  A capped pull downloads over plain HTTP instead of Xet. See "Capping
  download speed (`--max-rate`)" below.

Behavior worth knowing:

- **File selection shows existing archive coverage** (spec 0023).
  Both `pull` and the `discover` file picker identify the active archive.
  Directory and root shard-set rows show `[archived 2/6]`, or
  `[not archived]` when none of their files are; expanded
  rows show each file's status. Counts refer to the files in that row,
  so a partial quant remains visibly incomplete. All files remain
  selectable, including ones already archived.

  `[archived]` means a recorded copy is present, available sizes agree,
  and its recorded SHA256 matches the Hub's declaration.
  `[archived: size only]` uses the weaker name-and-size comparison
  when comparable hashes are unavailable. Neither marker is a fresh
  checksum check: same-size local corruption requires `verify` to
  detect. Missing payloads, local size mismatches, changed upstream
  metadata, and unavailable status have distinct markers; group rows
  also report those exceptions, and `[size only N]` counts the members
  credited by the weaker comparison. Unreadable metadata does not mean
  zero files archived, and does not prevent choosing a pattern.
  README/license files archived by a pick-files pull show
  `[recorded: comes with every pull]`: a copy is on record, but in the
  relocated docs folder the record cannot tell it apart from a nested
  document of the same name in a whole-repo snapshot, so it is not
  counted as `[archived]` and its bytes are not checked. It never
  affects your pattern, because every pull fetches the repo's docs
  whatever you select. This remains true even if only one possible
  source path exists upstream today. A separate unambiguous copy still
  counts as `[archived]`; model-weight coverage is unaffected.

  Coverage is a read-only observation of this source repo in the
  selected archive. Unrecorded files, staging data, and runtime caches
  do not count. Copies in selective and whole-repo layouts count once
  per Hub file; problems with another recorded copy remain visible.
  A marker does not promise that a later pull into a different layout
  will skip a transfer. The pull planner still determines what to do
  after selection. Listing status reads records and file metadata,
  without hashing model weights or making additional Hub requests.

  An archive not yet converted to one directory per source repo
  (ADR 0003) shows every file as `[status unavailable]`: a repo's files
  may sit under another repo's directory there, so a per-repo answer
  could claim `not archived` for bytes you hold. The pull still refuses
  such an archive (exit 2, naming `migrate`); `discover` reaches that
  refusal after the picker rather than before it.

- **The interactive file listing pages instead of walling** (spec
  0018). A repo whose listing fits your terminal prints every file,
  one row each, size then path and archive status, then a single key
  line (`q = quit`) and the pattern prompt. A repo whose listing would
  overrun the screen opens
  on a **roll-up** instead — one line per top-level directory and one
  per sharded weight set, each with its file count and total size,
  everything else listed individually, because the fact that decides
  your pattern is which groups exist, not the 166 shard names inside
  them. For example, with one quant already archived (archive header
  and status explanation omitted here):

  ```text
  files in unsloth/Kimi-K3-GGUF (171 files, 6.9 TiB):
      25.5 KiB  .gitattributes  [not archived]
      43.5 KiB  README.md  [recorded: comes with every pull]
     630.0 GiB  UD-IQ1_M/                 15 files  [archived 15/15]
     ...
       1.4 TiB  UD-Q4_K_XL/               32 files  [not archived]
     862.4 MiB  mmproj-BF16.gguf  — vision projector  [not archived]
  f = list every file (paged), q = quit
  files to pull (comma-separated patterns, e.g. *UD-IQ1_M* or *.gguf,*mmproj*):
  ```

  A full-weights snapshot has no directories at all — it is ~96 files
  of `model-NNNNN-of-NNNNNN.safetensors` at the root — so a shard set
  rolls up the same way a directory does, and its line names the set as
  a pattern you can paste (`model-*.safetensors`). This example shows
  a partly archived set, with the archive header and explanation omitted:

  ```text
  files in Uniboshi/Kimi-K3-Abliterated-V1 (113 files, 1.4 TiB):
       1.1 KiB  README.md  [recorded: comes with every pull]
       7.1 KiB  config.json  [archived: size only]
       ...
       1.4 TiB  model-*.safetensors       96 files  [archived 40/96]
      57.0 MiB  model.safetensors.index.json  [not archived]
       2.7 MiB  tiktoken.model  [not archived]
  f = list every file (paged), q = quit
  files to pull (comma-separated patterns, e.g. model-*.safetensors or *.gguf,*mmproj*):
  ```

  Directory is the outer rule, so shards inside `UD-Q4_K_XL/` stay
  under the directory; a set needs more than one member to earn a line.
  The same convention drives the incomplete-shard-set advisory, so the
  listing and that warning can never disagree about what a set is.

  The roll-up summarizes and never replaces: `f` lists every file, one
  screen at a time, with `m` for the next page, `b` for the previous,
  and `s` back to the roll-up. Nothing is fetched in either direction —
  the whole file list arrived with the metadata call the pull already
  made — so paging is free and the footer's total (`showing 21-40 of
  171`) is a true count, not a running tally. Groups appear in hub
  order, at the position of their first file; nothing is sorted or
  ranked. You can type a pattern at any frame, including page four,
  without paging back.

  A directory whose total is a floor — because the hub reports no size
  for one of its files — is marked with a trailing `+` (`369.8 GiB+`),
  and the header says `at least`. That is the number you weigh against
  free disk, so it says when it is understating.

  Two consequences of the key line worth knowing. **Keys are only keys
  where a key line is showing.** Every interactive frame offers `q`, so
  `q` quits from any of them — exit 0, one plain line, nothing pulled
  (spec 0021). The other four keys are frame-local: `f`, `m`, `b` and
  `s` mean something only inside a windowed listing, so on a listing
  that fits — which has nothing to expand, no page to advance to and no
  summary to return to — all four are patterns, not keys. A pipe offers
  no keys at all, so a bare `q` there is still a pattern matching a file
  named `q`.

  One consequence of the two verdicts having different sources: with a
  terminal on stdin but a pipe on stdout (`pull … | tee log`), the
  listing takes the pipe path, so a typed `q` is a pattern and ends in
  the no-match error, while Ctrl-D at that same prompt is a clean quit.
  Both follow the stated rules — a key needs a key line, and
  answerability reads stdin — but it is the one combination where they
  visibly disagree. And keys match the
  whole answer before the comma split, so `f` is the key but `f,` and
  `f, *.gguf` are pattern lists; `q,` is how you archive a file actually
  named `q`. Since patterns match the full repo path and want a leading
  `*`, a real pattern never collides.

  Inside a windowed listing all five of `f m b s q` are keys whether or
  not the frame currently acts on them: pressing one that does nothing
  here re-prompts with a line saying why, rather than being read as a
  glob. `m` on the last page answers `no further pages — b, s, q, or
  type a pattern` and asks again. The roll-up's prompt also names one
  of the repo's own directories in its example (`*UD-Q4_K_XL*`), since
  typing a directory name without wildcards matches nothing — patterns
  are matched against the full repo path.

  **Piped and redirected runs remain flat**: no roll-up, no window,
  no key line — the full listing includes the same archive annotations
  and explanation. Input semantics are unchanged. A pipe has no scroll
  problem; it has a file.
- **Every pull states its size before moving bytes.** Whatever the
  mode — `--include`, interactive, `--whole-repo` — the pull runs a
  disk preflight (refusing with exit 3 when the archive volume is
  short) and asks one confirmation stating what this run will
  download: "pull 2 of 2 files (4.6 GiB to download) from …?". `--yes`
  auto-accepts exactly this prompt. Declining it — `n`, or Ctrl-C or
  Ctrl-D at a terminal — prints `nothing pulled: size confirmation declined` and
  exits **0**: you answered the question, so nothing failed. The same
  holds for the every-weight confirmation and for `q` at the file
  listing, matching `remove`'s declined confirmation.
- **Companion-artifact advisories.** Before the confirmation, the pull
  checks the repo tree against a curated rules table (data, not
  inference) and prints an advisory when your selection leaves a known
  companion behind: `*mmproj*` vision projectors, `*mtp-*`
  speculative-decoding heads, `*imatrix*` calibration data, and
  partially selected shard sets — each naming the exact `--include`
  fix. Two cross-repo checks ride along: an adapter repo whose declared
  base model isn't archived, and a quant repo whose full-precision
  master isn't archived — each naming the follow-up `llm-preserver
  pull` command. (A third check, warning that an explicit `--model`
  contradicted the declared base, went with the flag: no override can
  misfile a pull when the repo id names the directory.)
- **Non-interactive runs never hang or die vaguely.** When stdin
  cannot answer a prompt (cron, CI, piped input exhausted), the pull
  exits 2 with a message naming the bypass — `--yes` for the size
  confirmation, `--include <pattern>` or `--whole-repo` for the file
  listing. The exception is a pull with nothing to do — it asks no
  questions (next bullet), so a scripted re-pull of an already-complete
  selection exits 0.

  **An unanswered prompt is not a declined one.** The split is stdin:
  a terminal means a human is typing, so Ctrl-C and Ctrl-D are both
  that prompt's decline (exit 0) — click reports the two identically,
  and `remove` has treated an interrupted prompt as a decline since
  spec 0010. No interactive stdin means nobody can answer, so the same
  EOF is the scripted fault above (exit 2). Answerability is a question
  about who is typing, which is why it reads stdin rather than the
  stdout verdict that decides whether a listing gets a window.

  Ctrl-C **during a transfer** is unchanged: bytes have moved, so it
  prints the resume command and exits 130. The difference is not which
  key was pressed but whether the pull had started.

- **Re-pulls are idempotent, and a complete one asks nothing.** A
  file already archived with a matching hash is skipped ("already
  archived"); nothing re-downloads. When *every* selected file is
  already archived, no confirmation is asked at all — the destination
  was never in question, so there is nothing a yes or no could change:
  the per-file "already archived" lines
  and the "nothing to pull" summary print, the final line reads
  "`<repo>` is already archived in `<dir>`; nothing new to pull", and
  the command exits 0. The first `--whole-repo` run that finds everything
  archived also records that the archive holds the whole repo, and ends
  with "was already archived; recorded it as a whole-repo pull, no files
  pulled" instead; repeating it writes nothing (spec 0041). (Any answer would reach the same no-op, so the
  question is not worth your keystroke.) A selection with any work
  left — a new file, an unrecorded on-disk file to adopt, a
  `--refresh-docs` replacement — asks the usual questions. A file
  whose upstream content *changed* is a hard stop — the archive never
  silently overwrites. Every planning stop names the model directory
  holding the conflicting record, not just the path relative to it, so
  the file it refused to touch can be found without deriving where it
  lives.
- **A changed documentation file hands you the command that resolves
  it** (spec 0020). The stop names the way out and then prints, on
  stderr immediately below the error, the exact command that takes it —
  repo id, absolute archive path, one `--include` per pattern, and
  `--refresh-docs` appended:

  ```text
  error [integrity]: gguf/docs/unsloth--Qwen3.6-27B-MTP-GGUF/README.md
  (in /archive/models/unsloth/Qwen3.6-27B-MTP-GGUF) is recorded with size
  5651 but the hub reports size 5826 and publishes no hash to compare;
  the archive is payload-immutable — re-run with --refresh-docs, which
  replaces every documentation file whose upstream content changed, not
  only this one; archived copies are kept under a dated name
  to replace every changed documentation file and finish this pull:
  llm-preserver pull unsloth/Qwen3.6-27B-MTP-GGUF /archive --include '*Q8_0*' --refresh-docs
  ```

  This matters most when the pull was shaped inside `discover`, which
  has no `--refresh-docs` flag of its own and leaves nothing in your
  shell history to append one to. Unlike the resume hint below, the line
  prints on *every* pull that hits the stop, including one you typed in
  full — what history lacks there is the flag, not the shape. `--plan`
  prints it too, without `--plan` in the composed command: the follow-up
  you want is the real pull. A changed *weight* prints no command,
  because there is no override for one. Exit code is 5 either way.

  **The flag is plan-wide, and the error names only the first
  conflict.** The stop raises on the first changed doc it plans, so it
  cannot list the others without planning past its own refusal — but
  `--refresh-docs` replaces *every* changed doc in the pull, which can
  include the LICENSE as well as the model card. The wording says so
  rather than implying a single file. Before pasting, read the
  `will replace changed file <path> (--refresh-docs); archived copy
  kept as <dated name>` lines the re-run logs above its size prompt:
  that is the full list, and the prompt is your last stop (the composed
  command deliberately omits `--yes`).
- **A changed file hands you the command that resolves it** (spec
  0027). The same stop on any other file that is not a weight, such as
  a chat template upstream fixed after release, names `--replace` and
  prints the command with the file's hub path as the pattern
  (glob-escaped, so it matches only that file):

  ```text
  error [integrity]: hf-snapshot/chat_template.jinja (in
  /archive/models/tencent/Hy4-flash) is recorded with size 17250 but the
  hub reports size 17235 and publishes no hash to compare; the archive is
  payload-immutable — re-run with --replace naming this file to replace
  it; the archived copy is kept under a dated name
  to replace this file, keep the archived copy, and finish this pull:
  llm-preserver pull tencent/Hy4-flash /archive --whole-repo --replace chat_template.jinja
  ```

  Unlike `--refresh-docs`, `--replace` affects only the files you name.
  The stop names one file at a time: if three files changed, the
  pasted command stops on the second, and its own recovery line adds
  that file to the first one's `--replace`. Planning never lists every
  conflict up front (spec 0027 non-goal). The composed command replays
  every `--replace` and `--refresh-docs` the run already had, and so
  does the Ctrl-C resume hint, so a resumed run never stops again on a
  file it was told to replace.

  After the replacement, the artifact holds files from two commits:
  the new file is recorded at the pull's commit, the rest keep their
  own. `show` prints a `Revision` column for that reason, and marks
  each kept copy `(superseded <date>, was <path>)`. Kept copies count
  toward `status`'s size but never toward its missing-checksum flag.
  `verify` audits them like any other recorded file, and
  `remove --include '<dir>/<name>.superseded-*'` deletes one when you
  no longer want it. `--plan` marks each replacement "replaces the
  archived copy, kept as <dated name>", with the same name the real
  pull will use.

  A replacement never deletes anything. If a pull is interrupted
  partway through one, `verify` reports the model incomplete or invalid
  with the dated copy as unrecorded, and re-running the same command
  finishes the job. If the new file had already moved in, it is
  recorded without a download. If not, the bytes still in staging are
  reused, so nothing is fetched from the hub again while staging is
  intact. Kept and recovered copies are re-locked before the record is
  written.
  If upstream changed the file *again* before the re-run, the file in
  place is an intermediate version that nothing recorded. The re-run
  keeps it too, under its own dated name, recorded with commit
  `unknown`, and logs a warning saying so. Then it downloads the newest
  version, so nothing is ever deleted. This only happens when the
  recorded copy is found unrecorded at a dated name, which is the sign
  of an interrupted replacement. A file that matches neither its record
  nor the hub, with no such sign, may be damage, so the pull refuses
  (exit 5) and points to `verify`.

  A file whose name is too long to fit the dated suffix (the limit is
  255 bytes per filename) cannot be replaced by any flag. The stop says
  so and prints no command; the route is `remove --include` and then
  `pull`.

  When the hub publishes no hash for the file, recovery can only match
  it by size. If upstream changes it again to a same-size version
  before the re-run, the recovered bytes are recorded at the newer
  commit: the same best-effort rule as every hash-less re-pull.

  `--revision` and `--replace` rarely meet. The spec 0024 guard
  refuses a `--revision` pull into an artifact recorded at a different
  commit, and that check compares the artifact's latest commit only.
  So the two combine after an intermediate default-branch pull that
  advanced the artifact without touching the changed file. The stop and
  its composed command then work as usual, and the command replays
  `--revision <sha>`.
<!-- Stall math source: https://github.com/huggingface/xet-core
  (Apache-2.0), xet_runtime/src/config/groups/client.rs —
  read_timeout 300s, retry_max_attempts 5, retry_base_delay 3000ms;
  fetched 2026-07-13. Re-verify there before editing the numbers. -->
- **A frozen progress bar usually heals itself — give it minutes,
  not seconds.** The byte-transfer layer tolerates 300 seconds of
  connection silence before it counts a stall, then retries up to 5
  times with exponential backoff (3-second base) — all silently at
  default logging. A bar that stops moving is therefore often a stall
  the client is already handling, and it can take ~6 minutes to prove
  it: reach for `--hf-logging` (or patience) before Ctrl-C, and watch
  the stall and retries explain themselves. In captured output, where
  there is no bar to watch, `--progress` tells the two cases apart: a
  healthy transfer's 30-second lines show a moving byte count and a
  nonzero rate, while a stall reads `0 B/s` line after line on the
  same `downloading` file (see
  "Agent-driven pulls" below). If you do interrupt, the
  resume hint below has your back. Power users can tune the client's
  own knobs (`HF_XET_CLIENT_READ_TIMEOUT` and friends) as environment
  variables — the tool passes its environment through to the client
  and wraps none of them in flags.
- **Interrupted pulls are safe to retry.** Re-run the same command;
  completed files in staging are reused (they tick by instantly with
  no progress bar), and the record is only ever written after every
  selected file is fully on disk and hashed. The one file that was
  *in flight* at the interruption restarts — a file only counts once
  it is complete — though the transfer backend's chunk cache usually
  makes the restart much cheaper than a full re-download. (The
  client's bars show two phases per large file — "downloading bytes"
  then "reconstructing file" — that's its Xet chunk transfer, not
  two downloads.)
- **Abandoning an interrupted pull.** Downloads stage into
  `<archive-root>/.staging/<owner>/<repo>/` (a sibling of
  `models/` — the model only appears under `models/` once every file
  is staged, verified, and moved, which is why a mid-pull model is
  invisible to `status`). The staging directory is deleted on pull
  success; after an interrupt it holds the completed files and the
  transfer client's partial-download bookkeeping. If you decide not
  to finish the pull, delete that model's staging directory by hand —
  nothing under `.staging/` is referenced by the archive, so removing
  it only costs the resume head start.
- **When the cleanup itself cannot finish.** Deleting that staging
  directory is the pull's last act, and it happens *after* the payload
  is archived, hashed, and recorded — so it cannot fail the pull. If
  the delete is refused (a network share that renames a still-open
  file rather than unlinking it will answer `ENOTEMPTY`), the pull
  still **exits 0** and prints one warning naming the leftover path
  and saying the archive is complete. What remains is the transfer
  client's own bookkeeping, typically a few KiB.
  **Nothing clears it for you.** Delete that directory by hand when
  convenient; re-pulling the repo will not do it, and `remove` would
  take the archived model with it. Until it is gone, `verify --staging`
  counts it like any other leftover (spec 0012 counts the whole leaf on
  purpose), so a fully archived model keeps appearing in that report —
  a tiny byte total next to a file count near the repo's is the tell.
  An automatic clear was designed and cut: the transfer client creates
  its `.cache/` scaffolding *before* the first network request, so a
  running pull's staging directory is indistinguishable from dead
  leftovers, and clearing it kills that pull.
- **The resume-command hint.** A different line from the doc-refresh
  recovery command above, with a different lead-in and a different
  trigger: this one is owed to a *transfer* you may want to continue,
  that one to a *stop* you need to clear. They cannot both appear on one
  run — the doc stop fires during planning, before any transfer starts.
  When the pull's shape came from the
  interactive file listing (patterns you typed at the prompt, so your
  shell history doesn't have them), the pull prints one line right
  after the confirmations, before the first byte moves:
  `to continue this pull later: llm-preserver pull <repo-id> <path>
  --include '<pattern>'`. It is the exact
  direct command that reproduces this pull — absolute archive path
  (works without `LLM_PRESERVER_ARCHIVE` and from any directory),
  shell-quoted patterns. `--hf-logging` rides along when the pull ran with it — the
  stalled-transfer scenario the hint serves is the one that flag
  exists for (`--verbose` does not; the hint replays the pull's
  shape, not general diagnostics). `--progress` rides along the same
  way, placed after `--hf-logging`, so a resumed agent-driven pull
  keeps the output it was started with; the doc-refresh recovery
  command and the `--plan` follow-up carry it too. A pull run with `--revision`
  replays it as `--revision <resolved commit>`, never the branch or
  tag you typed, so the continue lands on the same tree even if the
  branch moves in the meantime. The doc-refresh recovery line pins the
  commit the same way.
  Because re-pulls are idempotent, running it later downloads only
  what is still missing. Ctrl-C during the transfer prints the hint
  as the final line — directly above your next shell prompt — and
  exits 130 (128 + SIGINT); that interrupt-time print happens on
  *every* pull, including one whose shape you typed yourself (where
  it usefully carries the resolved selection your history entry may
  lack). Only the transfer-start print is skipped when you typed
  `--include`/`--whole-repo` yourself: that command is already in
  your history. The hint spells the command `llm-preserver …` — paste
  it as-is after installing the CLI on your PATH (README → "Install
  the command on your PATH"), or prefix `uv run` and run it from the
  project directory. Note the line carries your machine's absolute
  archive path — worth trimming if you paste terminal output into a
  public issue.
- **Gated/private repos** use Hugging Face's own login: run
  `hf auth login` once (or set `HF_TOKEN`). The tool takes no token
  flags and never stores or logs the token. Logging in also helps
  *public* pulls — anonymous requests get lower hub rate limits (the
  client prints a warning suggesting `HF_TOKEN` when unauthenticated).

Exit codes name the fault domain so failures can be triaged without
reading source:

| Code | Domain | Typical cause / next step |
| --- | --- | --- |
| 0 | success | files pulled, including a capped pull that **deferred** files over 50 GB (its end lines name them and print the uncapped command; the record does not list them until that command runs); also nothing left to pull (an already-complete re-pull), and a **declined prompt** — `q` at the file listing, `n` at either confirmation, or Ctrl-C / Ctrl-D at any of them on a terminal (before any transfer starts; an interrupt mid-transfer is still 130). Nothing was pulled, but nothing failed; read the final line, not the exit code, to tell the two apart |
| 1 | archive/usage | path is not an archive; bad arguments |
| 2 | user input | malformed or unknown repo id; a produced `@NAMESPACE/NAME` id (use `admit`); gated repo not accepted; no matching files; an invalid `--max-rate` or `LLM_PRESERVER_MAX_RATE` value; an uncapped file over the 50 GB plain-HTTP limit that the client fetched over plain HTTP (`HF_HUB_DISABLE_XET` set, `hf-xet` not installed, or a file the hub serves without Xet metadata — the message says which); a capped pull that would be left with only docs once its over-50 GB files are deferred, or that reaches a file of undeclared size over the plain-HTTP limit (see [Capping download speed](#capping-download-speed---max-rate)); a prompt that **could not be answered** because stdin is not interactive (the message names the bypass) |
| 3 | local environment | network unreachable, disk full — check your machine; a Xet download that failed inside the client, which names the staging directory when the file could not be written (a full disk, or storage that stalled or reconnected: check it, then rerun); also **another pull of the same repo is running**, from this machine or another (see [Running pulls in parallel](#running-pulls-in-parallel)) |
| 4 | hub-side | 5xx or rate limiting — retry later; not your fault. Exception: a server error in the middle of a Xet transfer exits 3, because the client reports every failed Xet transfer the same way; the message keeps the server's status, so read it before checking your machine |
| 5 | integrity | hash mismatch after download that the plain-HTTP retry could not fix: the retry failed too, the pull was already on plain HTTP, or the file is over the 50 GB plain-HTTP limit (see [Hash mismatches and the plain-HTTP retry](#hash-mismatches-and-the-plain-http-retry)). The file never entered the archive |
| 130 | interrupted | Ctrl-C during the transfer — paste the resume hint (printed as the last line) to continue |
| 129 / 143 | terminated | the terminal or SSH session closed (SIGHUP, 129) or a plain `kill` (SIGTERM, 143) during the pull, a confirmation prompt included — the same unwind as Ctrl-C: the repo's claim is released, staged bytes stay, and the resume hint is the last line when the terminal can still show it. Under `nohup`, SIGHUP stays ignored and the pull runs on |

The same codes and domains run through every command. `sources` adds
its own causes (git missing or unreachable hosts at 3, failed git
fetches at 4, altered bare repos at 5); see
[sources → Exit codes](#exit-codes-sources); `pair` adds input
problems collected at 2 and size drift at 5 (see
[pair → exit codes](#--json-and-exit-codes-pair)). In a `--json` envelope the
Domain column appears as `fault_domain`, lowercased and hyphenated
(`archive-usage`, `user-input`, `local-environment`, `hub-side`,
`integrity`, `interrupted`, `terminated`; `success` on 0).

## Pulling a branch, tag, or pinned commit

A Hugging Face repo is a git repository, and `pull` reads its
**default branch** (usually `main`) unless told otherwise. Most repos
keep everything there. Some publishers do not: they put each variant or
quantization on its own **branch** or **tag** and leave `main` holding
something else, such as a README, metadata, or calibration material.
Pulling such a repo without `--revision` succeeds, hashes, records, and
exits 0, and what it preserves is the wrong tree.

The case that prompted this option is `turboderp/GLM-5.3-Flash-exl3`.
Observed on 2026-10-20:

| revision | resolves to | files | contents |
| --- | --- | --- | --- |
| `main` (default) | `ef396bc0…` | 7 (~0 GiB) | calibration traces (`cal_trace.*`) and a benchmark prompt file |
| `4.05bpw` | `2a30229e67012798ba9f0cd832bb78abf4c363d5` | 31 (153.8 GiB) | the deployable EXL3 model: config, tokenizer, chat template, safetensors shards |

The repo has a branch per bits-per-weight (`4.05bpw`, `3.05bpw`,
`2.05bpw`, ...). The model card usually says which branch is which;
the repo's **Files and versions** tab on huggingface.co has a branch
picker.

```bash
# check first: which tree, which commit, how big
llm-preserver pull turboderp/GLM-5.3-Flash-exl3 ~/models \
    --revision 4.05bpw --whole-repo --plan
# plan: pull from turboderp/GLM-5.3-Flash-exl3 into …/models/turboderp/GLM-5.3-Flash-exl3
# revision: 4.05bpw resolves to commit 2a30229e67012798ba9f0cd832bb78abf4c363d5
#      1.7 KiB  .gitattributes
#      ...
#      8.0 GiB  model-00001-of-00019.safetensors
#      ...
# total to download: 153.8 GiB (31 of 31 files)

# maximum reproducibility: pass the commit itself
llm-preserver pull turboderp/GLM-5.3-Flash-exl3 ~/models \
    --revision 2a30229e67012798ba9f0cd832bb78abf4c363d5 --whole-repo
# revision: commit 2a30229e67012798ba9f0cd832bb78abf4c363d5
```

**Selectors versus the pin.** A branch or tag is a convenient but
*mutable* name: the publisher can move it to a new commit at any time.
A commit SHA is immutable. So `--revision` works like this:

1. The value (branch, tag, `refs/pr/N`, or a full 40-character commit)
   is sent with the one metadata request the pull already makes. The
   hub answers with the file list *at that revision* and the full
   commit it resolved to. A branch or tag resolves afresh on every run;
   a full commit always means the same tree.
2. That commit is printed before anything else happens
   (`revision: 4.05bpw resolves to commit 2a30…`, or
   `revision: commit 2a30…` when you passed the commit), on real pulls
   and in `--plan`.
3. Every file downloads at that commit, never at the branch name, so a
   branch moving mid-pull cannot mix two trees.
4. The record pins that commit, both at the artifact level and on every
   file (`revision` in `model-record.json`). A branch or tag name is
   never stored. It was a selector for one run, not provenance, and the
   record schema rejects anything but a full commit.
5. Every command the tool prints for you to paste later (the resume
   line, the `--plan` follow-up, the `--refresh-docs` recovery line)
   carries `--revision <resolved commit>`, not the branch. A resumed
   pull continues the exact tree you started, even if the branch has
   moved since.

Without `--revision`, nothing changes: the default branch, the same
output, and commands without the flag.

**`repo@revision` is not supported.** `pull owner/repo@4.05bpw` is
rejected as an invalid repo id (exit 2). A separate option keeps repo-id
validation strict and avoids ambiguity with branch names that contain
`/` (`feature/q4` passes through verbatim).

**Short commits are not accepted.** The hub rejects a 7-character SHA
as an unknown revision. Copy the full 40 characters from the commit page.

**Errors.** An unknown branch, tag, or commit exits 2
(`error [user input]: repo, revision, or file not found ...`), the same
as an unknown repo or a gated repo you have no access to. No staging
directory, record, or model directory is created. An empty
`--revision ""`, or a bare `.` or `..` (which an HTTP client would
quietly turn into a default-branch request), exits 2 before any network
call. If the hub ever
answers with something that is not a full commit, or answers a commit
request with a *different* commit, the pull stops as a hub-side fault
(exit 4) rather than pin it.

**One artifact holds one tree** (ADR 0003 gives one directory per
repo). If the artifact a `--revision` pull would land in is already
recorded at a *different* commit, the pull stops during planning, before
any byte moves (exit 5, `error [integrity]`). The message names the
archived commit. Two revisions often share no file names: two GLM bpw
branches ship different shard counts, and a `config.json` can differ by
one digit at the same size. Without this stop they would merge into one
directory whose record named only the newest commit. To add more files
from the tree you already archived, pass `--revision <archived commit>`.
To switch to another revision, `remove` the archived artifact first.
The same stop fires when a branch you pulled earlier has since moved, and
the archived commit is the way to keep extending what is there. Keeping
several revisions of one repo side by side is not supported.

The stop guards `--revision` pulls only. A plain pull (no `--revision`)
into a model keeps its existing behavior, because `main` moving between
pulls is the normal way to add another quant months later. That also
means a plain pull into a directory you filled from a branch can merge
default-branch files into it, limited only by the per-file immutability
checks. When a repo keeps its models on branches, use `--revision` on
every pull of it.

`discover` has no `--revision`; its handoff pulls the default branch.
For a repo that keeps its models on other branches, take the repo id
from discover and run `pull --revision` yourself.

## Running pulls in parallel

Pulls of **different** repos can run at the same time, from any number
of terminals or machines sharing one archive. Each writes only inside
its own `.staging/<owner>/<repo>/` and `models/<owner>/<repo>/`, so two
repos under one owner do not meet either.

Two pulls of the **same** repo cannot. They would share one staging
directory and one record: the first to finish clears staging under the
second, and the later record overwrites the earlier one. So a pull
claims its repo for as long as it runs, with a small marker file at
`.staging/<owner>/<repo>/.llm-preserver-pull.json`, and a second pull
of that repo is refused at **exit 3**:

```bash
# error [local environment]: another pull of unsloth/Qwen3.6-27B-GGUF is in
#   progress (host host-a, pid 41822, started 2026-10-23T09:14:02+00:00); its
#   marker is /archive/.staging/unsloth/Qwen3.6-27B-GGUF/.llm-preserver-pull.json.
#   Wait for it to finish; ...
```

- **When.** A typed `--include` / `--whole-repo` pull is refused before
  it calls the hub. An interactive pull, a `--revision` pull, and the
  `discover` handoff have already fetched the file listing by then, so
  they are refused after the listing, before planning and before any
  confirmation. The claim is held while you answer the size and
  every-weight confirmations.
- **`--plan` is never refused** and never takes the claim. It writes
  nothing, so asking what a pull would do while that pull runs is safe.
- **The marker goes away on its own** when the pull ends: success,
  nothing to pull, a declined prompt, any error, Ctrl-C mid-transfer,
  a plain `kill` (SIGTERM, exit 143), and closing the terminal or SSH
  session (SIGHUP, exit 129) all remove it. A `kill` or a closed
  terminal while a confirmation prompt is waiting exits 143 / 129 too:
  nobody answered, so it is not reported as a decline. On success the
  marker is the last thing removed from the staging directory, so a
  second pull cannot claim the repo while this one is still cleaning
  up. The resume command works unchanged.
- **`nohup` keeps working.** A pull started with SIGHUP ignored
  (`nohup llm-preserver pull … &`) keeps it ignored: closing the
  terminal does not end it, and its marker stays until it finishes.
- **A hard kill** (`kill -9`, a crash, a power loss) cannot be caught
  and leaves the marker behind. On the **same machine**, the next pull sees that the recorded
  pid is no longer running (or is its own pid, as in a container whose
  entrypoint is always pid 1), clears the marker, prints one line saying
  so, and proceeds. If that stale marker cannot be deleted (another
  user's staging directory), the refusal says so and names the file. A marker from **another machine** is never cleared
  automatically, however old: this tool cannot see that machine's
  processes, and the two clocks need not agree. The refusal prints the
  marker's path. If that pull is not running, delete the file and re-run.
  There is no `--force` flag.
- **A marker this tool cannot read** (wrong shape, a symlink,
  permissions, a stale network handle) is refused with its path in the
  same way and is never deleted for you.
- **Hostnames.** "Same machine" means the same `hostname`. Give every
  machine that pulls into a shared archive a distinct one. Two machines
  that share a hostname judge each other's markers by pid: the second
  sees the first's live pid as missing on its own machine, treats the
  marker as stale, and **both pulls run**, which is the clobbering this
  guard exists to prevent. The same holds for a container that shares
  the host's hostname (`--uts host`, or `--network host` with some
  runtimes) but has its own pid namespace: give it its own hostname.
  A laptop whose hostname changes with the
  network has the safe failure: it sees its own old marker as foreign
  and refuses, and the fix is deleting the printed file.
- **A hub file with the marker's name.** A selection that includes a
  root-level file named `.llm-preserver-pull.json` would download over
  the marker, so it is refused at exit 2 (`pull` and `--plan` alike).
  Exclude it from the selection.
- **A read-only `.staging/`** refuses every pull at exit 3 ("cannot
  create the pull marker"), including a re-pull with nothing new to
  download, which used to finish without writing anything. Pulls need
  a writable `.staging/` to claim the repo; `--plan` does not.
- **Disk space is checked per pull.** Two large pulls that each fit on
  their own can overrun the volume together. The one that runs out
  exits 3 with its staging directory intact, so re-running it resumes.
- **In-flight models look incomplete.** `status` and `verify` may show a
  model as incomplete while its pull is still running, until its record
  lands. Over a network mount, another machine can see that state for a
  few seconds longer.

## Agent-driven pulls (`--progress`)

When stdout and stderr are not a terminal (an agent, a pipe, a log
file), a default pull prints one `downloading n of m` line per file and
then nothing until that file lands. On a multi-GiB shard that is
minutes of silence, with no way to tell a healthy transfer from a
stall. `--progress` is the intended mode for those runs:

```bash
llm-preserver pull unsloth/Qwen3.6-27B-MTP-GGUF ~/models \
    --include '*Q8_0*' --yes --progress 2>&1 | tee pull.log
```

Every 30 seconds while the transfer runs, one self-contained line goes
to stderr:

```text
INFO llm_preserver.pull_progress: progress: 12.3 GiB of 45.6 GiB (26%), 85.2 MiB/s, ~6m46s left, downloading 3 of 12: Q8_0/model-00003-of-00012.gguf
```

The clauses are: bytes done of the whole pull's total (the hub-declared
sizes of every file still to download), the rate, the estimated time
left, and the file in flight. The same line changes its last clause for
the two phases that move no network bytes:

```text
INFO llm_preserver.pull_progress: progress: 12.3 GiB of 45.6 GiB (26%), 0 B/s, ~6m46s left, hashing 3 of 12 (41%): Q8_0/model-00003-of-00012.gguf
INFO llm_preserver.pull_progress: progress: 12.3 GiB of 45.6 GiB (26%), 0 B/s, ~6m46s left, copying 4 of 12 from local HF cache: Q8_0/model-00004-of-00012.gguf
```

`hashing` is the tool's SHA256 pass over a file it just downloaded,
with how far the hash has read; on a slow share a large shard takes
minutes, and the percentage shows it is moving. `copying` is the
Hugging Face client copying a file it already holds in its local cache
instead of downloading it. When any planned file has no hub-declared
size, the total is a floor and the line drops the percentage and the
estimate rather than print a guess as exact:

```text
INFO llm_preserver.pull_progress: progress: 12.3 GiB of at least 45.6 GiB, 85.2 MiB/s, downloading 3 of 12: Q8_0/model-00003-of-00012.gguf
```

How to read the numbers:

- **The rate is network bytes over the last 30-second window.** A stall
  reads `0 B/s`, even on a resumed pull whose earlier files were
  credited as done.
- **The estimate is what is left over the network average since the
  transfer started.** Files reused from staging or copied from the
  local cache count as done, so they shorten what is left, but they
  never make the link look faster. No estimate prints before any bytes
  have arrived.
- **The last line can read below 100%.** Progress counts bytes received
  over the network against the files' declared sizes. The Xet transfer
  backend can receive fewer bytes than a file holds (deduplication,
  compression), so a complete pull may finish at 99%. The summary's two
  byte counts make the difference visible.

A completed pull ends with one summary line, just before the
`pulled ...` line:

```text
INFO llm_preserver.pull_progress: transferred 45.4 GiB (archived 45.6 GiB) in 9m02s, 85.8 MiB/s average
```

`transferred` is bytes received over the network; `archived` is the
file bytes the pull finished. Bytes that did not cross the network get
their own clause, one per kind, each present only when it applies:

```text
INFO llm_preserver.pull_progress: transferred 33.1 GiB (archived 45.6 GiB) in 6m42s, 84.3 MiB/s average; reused 2 files (8.3 GiB) from staging; copied 1 file (4.2 GiB) from local HF cache; adopted 1.1 GiB already on disk
```

`reused ... from staging` is files a previous interrupted attempt had
already finished; `copied ... from local HF cache` is files the client
copied from its own cache; `adopted ... already on disk` is unrecorded
files in the model directory whose bytes already matched the hub hash.

When lines appear, and when they do not:

- Nothing prints while a prompt is waiting for an answer. The first
  line comes one interval (30 seconds) after the transfer starts, so a
  pull that finishes sooner shows only the summary.
- The summary prints only when a transfer happened. A re-pull with
  nothing new to download, a declined prompt, or a failed pull prints
  none; lines already printed before a failure stay printed.
- `--plan --progress` prints no progress lines (nothing transfers), but
  its follow-up command carries `--progress`.
- Progress never changes the exit code, the record, the manifest, or
  which bytes reach the archive. If the client stops reporting bytes,
  the lines get less precise; the pull does not fail.
- The interval is fixed at 30 seconds.

The format is documented for humans and agents to read, not promised
as a stable machine-parseable contract: wording and clauses may change
between releases. Match on the meaning (a moving byte count, a nonzero
rate), not on exact text.

## Capping download speed (`--max-rate`)

A large pull takes as much of the link as it can get, for as long as
it runs. On a shared connection that slows everything else on the
network for hours. `--max-rate` caps the pull's average download speed:

```sh
llm-preserver pull unsloth/Qwen3.6-27B-GGUF --include '*Q8_0*' --max-rate 20M

# or for every pull from this shell, including agent-driven and cron pulls:
export LLM_PRESERVER_MAX_RATE=20M
```

**Units.** A positive number with one `K`, `M`, or `G` suffix (either
case), meaning KiB/s, MiB/s, or GiB/s: bytes, in the same binary units
the tool prints sizes in. `20M` is 20 MiB/s. ISPs quote link speed in
bits, so divide a megabit figure by about 8.4 to get `M`: a 100 Mbit/s
link is about `11.9M`, so `5M` leaves a bit over half of it free. The
minimum is `64K` (about 0.5 Mbit/s): below it the pauses between reads
grow long enough for a server to drop the connection mid-file. A bare
number, zero, a negative value, a rate under the minimum, or any other
suffix (`20MB/s`, `20Mbit`) is refused at exit 2, so a cron job with a
typo fails instead of running uncapped.

**Where the value comes from.** `--max-rate` wins over
`LLM_PRESERVER_MAX_RATE`; an empty variable counts as unset. There is
no off switch: `0` is refused, so to pull uncapped from a shell that
sets the variable, unset it for that command
(`env -u LLM_PRESERVER_MAX_RATE llm-preserver pull ...`). When a pull
has something to download, one INFO line says the cap is on, at what
rate, which source set it, and that Xet is bypassed. A no-op re-pull
and `--plan` print none.

Behavior worth knowing:

- **Capped pulls do not use Xet.** The Xet client has no bandwidth
  setting, and its transfers cannot be slowed from outside it. The
  plain HTTP path can: the tool paces each chunk the client reads, so
  the server slows to match. A capped pull therefore downloads every
  file, Xet-backed ones included, over plain HTTP. Uncapped pulls are
  unchanged and still use Xet.
- **What skipping Xet costs.** Plain HTTP fetches each file over one
  stream, so a cap above what one stream reaches on your link will not
  be reached (Xet fetches in parallel). It also loses Xet's chunk
  dedup: Xet skips chunks it already holds, HTTP fetches every byte.
  On one first-time pull measured while building this (an 84 MiB GGUF),
  Xet moved 83.2 MiB and HTTP 84.1 MiB, about 1% more; on a re-pull of
  a quant that shares chunks with one already fetched, Xet may save
  more, and that has not been measured.
- **Smooth reads, not bursts.** While capped, the client reads about
  100 ms of the cap at a time (between 8 KiB and 1 MiB), so the network
  sees a steady rate rather than full-speed bursts with pauses between
  them. Idle time (hashing, prompts) earns no burst credit.
- **One cap per process.** Two capped pulls running at once can use up
  to twice the rate together. Give each a share, or run them one after
  another.
- **Files over 50 GB are deferred to a later, uncapped pull.** The
  Hugging Face client will not fetch a file larger than 50 GB
  (50 x 10^9 bytes, about 46.6 GiB in the units this tool prints) over
  plain HTTP, so a shard listed as 47.6 GiB is over it. A capped pull
  leaves such files out and archives everything else at the cap. Before
  anything downloads, it prints a `WARNING` block on stderr naming each
  deferred file and its size; the download total, the disk check, and
  the size question count only the files it will fetch. When the pull
  finishes (exit 0), it ends with a short reminder and two commands:

  ```text
  pulled <repo> into <model dir>
  WARNING: deferred 4 files (245.9 GiB) over the plain-HTTP limit; they are not archived yet
  to re-run this pull capped: llm-preserver pull <repo> <archive> --include <patterns> --max-rate 20M
  after this pull has finished, pull the deferred files without the cap (env -u clears LLM_PRESERVER_MAX_RATE for this one command): env -u LLM_PRESERVER_MAX_RATE llm-preserver pull <repo> <archive> --include <patterns>
  ```

  Run the last one when the link is free. It is the same pull without
  the cap: everything else is archived by then, so only the deferred
  files transfer, and they land in the same model directory and
  artifact as the rest. It always starts with
  `env -u LLM_PRESERVER_MAX_RATE`, so it runs uncapped even in a shell
  that exports the variable (or `unset LLM_PRESERVER_MAX_RATE` first and
  drop the prefix). It carries `--revision <commit>`, the commit the
  archived files are recorded at, so the deferred files come from the
  same upload as the rest even if the repo is re-uploaded before you
  run it (unpinned, a re-uploaded weight would stop it as a changed
  file). Re-running the capped pull later is safe: with everything else
  archived it downloads nothing, and prints the uncapped command again.

  If a deferred file is already complete in the staging folder
  (`.staging/<owner>/<repo>/`), because an earlier uncapped pull of the
  repo staged it before being interrupted, the capped pull **keeps that
  folder** instead of clearing it; the uncapped pull reuses the file and
  clears the folder when it succeeds. Until then `verify --staging`
  lists that folder. Do not `remove` it: that deletes the model. The uncapped command
  prints only after a capped pull finishes; an interrupted one prints
  its capped resume, as any pull does. Pasting the uncapped command
  early costs bandwidth, not bytes: its selection includes the capped
  files, so anything the capped pull had staged is reused.

  A capped pull still **refuses** (exit 2, before any transfer) when
  deferring would leave it with no weight file to fetch, only docs and
  configs, e.g. `--include '*Q3_K*'` on a repo whose Q3_K shards are all
  over the limit. It prints one command, the same pull without the cap,
  which finishes it in one run (pinned only if you passed `--revision`). `--plan` with a cap reports the same
  deferral or refusal, marks deferred rows, and prints the same commands.

  A file the hub lists with no size can only be caught when the client
  refuses it mid-pull. The pull then stops at that file (exit 2) with
  an uncapped command for it and the capped resume, and running the
  uncapped one clears the files the capped pull had staged before it,
  so the capped command downloads them again.
- **Ctrl-C works as usual**, including during a pause: exit 130 and a
  resume command that carries `--max-rate` (written out as a flag even
  when the cap came from the environment, so the pasted command is
  capped in any shell). `--plan` follow-up commands and the
  `--refresh-docs` / `--replace` recovery commands carry it too.
- **Progress still shows.** On a terminal without `--progress`, the
  client's own progress bar still draws. With `--progress`, the
  progress lines report the capped rate.
- **Only the payload is capped.** Hub metadata calls are small and run
  uncapped.

**Capping every process instead.** `--max-rate` caps only this tool.
To cap the whole machine, Xet transfers at full speed included, use the
operating system or the router:

- macOS: the dummynet traffic shaper, configured with `dnctl` pipes and
  `pf` rules. See
  [dnctl(8)](https://keith.github.io/xcode-man-pages/dnctl.8.html).
- Linux: `tc`. Shaping applies to *outgoing* traffic, so capping
  downloads means policing ingress or redirecting it through an `ifb`
  device. See [tc(8)](https://man7.org/linux/man-pages/man8/tc.8.html),
  [tc-tbf(8)](https://man7.org/linux/man-pages/man8/tc-tbf.8.html), and
  [tc-mirred(8)](https://man7.org/linux/man-pages/man8/tc-mirred.8.html).
- Most home routers offer per-device bandwidth limits or QoS, which
  cap the machine without any software on it.

## Hash mismatches and the plain-HTTP retry

Every downloaded file is hashed in staging and compared with the
SHA-256 the hub publishes before it moves into the archive. A file that
fails that check never enters the archive. Its staged bytes and the
client's bookkeeping for it are deleted, so nothing can reuse them.

Issue #85 is why the retry exists. A large pull to an archive on a
CIFS/SMB share failed the check twice on the same 12.5 GB shard. Each
attempt produced a *different* wrong hash, and the Xet client reported
success and logged nothing both times. The same shard fetched over
plain HTTP was correct. So when a file fetched the client's default way
fails the check, the pull deletes it and fetches that one file again
over plain HTTP:

```
WARNING sha256 mismatch for <path> from the client's default path: hub declared <hash>,
        local hash is <hash>; discarded — retrying once over plain HTTP
INFO    downloading 3 of 8: <path> (plain HTTP, retry)
```

- **Retry succeeds:** the pull goes on and the exit code is unchanged.
  The record marks the file `http-fallback`.
- **Retry fails too:** exit 5. The message names the hub's hash and
  both wrong hashes. Nothing from either attempt is kept.
- **The warning names the source of the bad bytes:** the client's
  default path, the copy staging already held, or the copy in the local
  Hugging Face cache. A file archived by the retry is recorded as
  `http-fallback` either way.
- **A dropped link during the retry** maps like a dropped link on any
  download: exit 3, not a traceback.
- **No retry when the pull itself downloaded the file over plain
  HTTP:** a capped pull (`--max-rate`), `HF_HUB_DISABLE_XET` set, or
  `hf-xet` not installed. A second try over the same transport would not
  be a different test. The mismatch is exit 5, as before.
- **Reused bytes are always re-fetched once.** When staging already
  held the file or the local Hugging Face cache had a copy, those bytes
  never crossed this pull's network. The pull fetches the file once from
  the network over plain HTTP, on any pull. Under a cap the retry keeps
  the cap. Without this, a corrupt cache copy would be copied again on
  every re-run.
- **No retry for files over 50 GB:** the client's plain-HTTP path
  cannot fetch them. Exit 5, and the message says the fallback is
  unavailable.
- **One retry per file, once.** The retry never loops. Later files
  still go through the client's default path. A file the hub publishes
  no hash for has nothing to mismatch, so it is never retried.
- With `--progress`, the meter starts the file over. The bytes of the
  failed attempt stay in the `transferred` total and the average rate,
  because the link carried them, and the summary ends with
  `; discarded <size> after a sha256 mismatch`.

Avoiding Xet for a whole pull, for example onto a network share you do
not trust under load: `HF_HUB_DISABLE_XET=1 llm-preserver pull …`.
Files over 50 GB cannot be fetched that way.

**What the pull records about the client.** Every pull that transfers
files logs the client stack once, before the first file:

```
INFO hugging face client: huggingface_hub 1.33.0, hf_xet 1.8.2
```

Each per-file line names the transport the pull asked for:
`(client default)` or `(plain HTTP)`. The record keeps both facts for
every newly fetched file, and `show` and `MODEL-RECORD.md` print them
in a `Transport` column:

| Transport | Meaning |
| --- | --- |
| `client-default` | The client chose Xet or plain HTTP per file inside the download, and nothing public reveals which. The record never says `xet`, because the tool cannot know it. |
| `http` | The tool knew the client was on plain HTTP: a cap, `HF_HUB_DISABLE_XET`, or no `hf-xet` installed. |
| `http-fallback` | The first fetch failed the hash check, and the plain-HTTP retry produced the archived bytes. |
| `unknown` | The bytes came from an earlier process: reused from staging, copied from the local Hugging Face cache, or archived before record schema v6. Never filled in later. |

The versions answer later questions such as "which files came through
hf_xet 1.8.0?" without re-downloading anything. hf-xet 1.8.2, the
locked version, is the newest patch release. It is not a confirmed fix
for the CIFS failure in #85. See the README install section for
installing the exact locked versions.

## pull --plan — dry run (verify, then run)

`--plan` runs the whole decision half of a pull — resolve the tree,
apply the selection rules, evaluate advisories, total
the sizes, check disk — prints the itemized result, and exits without
downloading or writing anything:

```bash
uv run llm-preserver pull unsloth/Qwen3.6-27B-MTP-GGUF ~/models \
    --include '*Q8_0*' --plan
# plan: pull from unsloth/Qwen3.6-27B-MTP-GGUF into …/models/unsloth/Qwen3.6-27B-MTP-GGUF
#      28.9 GiB  Qwen3.6-27B-Q8_0.gguf
#       12 KiB   README.md  — doc, rides along
# total to download: 28.9 GiB (2 of 2 files)
# disk preflight: ok (312.4 GiB free)
# advisory: tree ships mmproj-F16.gguf (vision projector); the
#   selection excludes it — add --include '*mmproj-F16.gguf'
# plan only: nothing downloaded, nothing written
```

Interactive pulls barely need it — every pull already shows the size
confirmation, and answering `n` walks away safely. `--plan` exists
for the *scripted* form, where `--yes` leaves no moment to look:
verify the command once with `--plan`, then run the identical command
without it. Details:

- Composes with every selection mode: `--include`, `--whole-repo`,
  and the interactive listing (the pattern prompt still runs; the
  plan prints instead of pulling).
- With `--revision`, a `revision:` line under the header names the
  branch or tag you asked for and the commit it resolved to, so you can
  check the immutable pin before starting a large transfer.
- Asks no confirmation prompts. Questions a real pull would ask
  ("selection covers every weight?") are resolved to the
  answer that lets planning continue and printed as `would ask:`
  lines — scripted for real, those still need a narrower
  `--include`.
- Exit codes are gateable: 0 when the pull would proceed; 3 (local
  environment) after the report when the disk preflight would refuse.
- The plan lists per-file sizes and marks already-archived skips —
  unlike the size confirmation, which deliberately shows counts only.
- One adjudicated exception to "downloads nothing": a repo shipping
  `adapter_config.json` gets that one small file fetched (temp dir,
  never the archive) so the adapter-base advisory is accurate; the
  output says so.

## pull --whole-repo — archive a whole repo (full snapshot)

Selective pull acquires runnable derivatives; `--whole-repo` acquires
the master copy — the original full-precision tree that later formats
derive from. Quantization is one-way lossy, so the original is the
only copy that can be re-quantized, fine-tuned, or loaded by
non-GGUF stacks later.

The scope is the *one repo you name*. On a quant repo it means every
quantization in that repo (rarely what you want — pull one
`--include` instead), and it never reaches across repos: archiving a
quant does not fetch its original, which lives in a separate repo —
the full-precision-master advisory names that follow-up pull when it
applies.

```bash
# archive the original Qwen3.6-27B tree (~54GB of safetensors shards):
uv run llm-preserver pull Qwen/Qwen3.6-27B --whole-repo ~/models
# → lands at models/Qwen/Qwen3.6-27B/ — the repo id, verbatim, with
#   nothing to confirm about the destination (ADR 0003)
# → refuses up front if the tree will not fit on the archive volume
# → confirms once with what will actually download:
#   "pull 14 of 14 files (50.3 GiB to download) from Qwen/Qwen3.6-27B?"
```

Snapshot behavior:

- **One confirmation, showing remaining work.** No per-file listing or
  pattern prompt — the selection *is* the tree. The prompt states what
  this run will actually download ("pull 3 of 14 files (9.1 GiB to
  download; 11 already archived)…"); per-file progress comes from the
  client's own progress bars plus an `n of m` log line per file.
  "Already archived" counts files *recorded* by a previous completed
  pull — an interrupted run records nothing, so its re-run still says
  the full file count even though completed staged files tick by
  instantly and their bytes are netted out of the GiB figure and the
  disk preflight.
- **Re-running a completed snapshot downloads nothing.** It reports
  "nothing to pull: every selected file is already archived" and
  exits 0 — no size prompt, no downloads.
- **One source repo per format subdirectory.** A second same-format
  snapshot from a *different* source repo is refused (two verbatim
  trees cannot share one directory honestly) — archive it under a
  different repo, or pull selected files instead. Re-running
  a snapshot of the same repo, and mixing selective + `--whole-repo`
  of the same repo, stay fine.
- **Disk preflight.** File sizes come from the same metadata call, so
  the pull refuses (exit 3, local environment) before downloading
  anything when free space at the archive path is short, stating
  required vs. available.
- **Interrupted pulls are safe to re-run.** An interrupted
  `--whole-repo` records nothing; re-running the same command
  re-plans the whole tree. Resume comes from the download client reusing files already
  fully downloaded into staging, and the disk preflight charges only
  the bytes still missing — a half-finished 300GB pull does not
  demand 300GB of free space again.
- **Tree fidelity.** The snapshot preserves repo-relative paths
  verbatim — sharded weights beside `config.json`, and README/LICENSE
  at their in-tree locations rather than the selective pull's
  `docs/<source-repo>/` directory (each snapshot owns its format
  subdirectory, so in-tree docs cannot collide). One consequence: if
  a selective pull of the same repo came first, its relocated doc
  copy remains and the snapshot adds the in-tree one — additive
  duplication, never a conflict.
- **Formats.** An original tree records as `hf-snapshot`; an
  `mlx-community/*` repo lands in `mlx/`; a GGUF repo snapshot lands
  in `gguf/` — same inference as selective pulls.
- **Gated originals** (Llama-style license acceptance) work exactly
  like gated quants: accept the license on the hub once, then
  `hf auth login` — no tool flags.

## discover — find a model by name and pull it

For when you know a model's *name* but not the exact repo id — the
step `pull` can't help with. `discover` closes the browser trip:

```bash
uv run llm-preserver discover 'qwen3 0.6b gguf' ~/models
# hub search results for 'qwen3 0.6b gguf':
#   1. Qwen/Qwen3-Embedding-0.6B-GGUF  —  181142 downloads · 2025-07-14
#   2. Qwen/Qwen3-0.6B-GGUF            —  38687 downloads · 2025-05-09
#   ...
# showing 1-20 of 20 — more (m)
# pick a model to explore (number; m = more, q = quit): 13
# model tree for unsloth/Qwen3-0.6B-GGUF:
# up — ancestry, root at top (picking a number climbs the tree):
#   1. Qwen/Qwen3-0.6B-Base  —  1062579 downloads   [original — no parent]
#   2.    └─ Qwen/Qwen3-0.6B —  27809311 downloads
#            └─ unsloth/Qwen3-0.6B-GGUF  [this repo — you are here]
# down — derivatives of this repo (picking drills into one):
# quantized versions:
#   3. ...
#   0. pull this repo (unsloth/Qwen3-0.6B-GGUF)
# showing 3-21 of 21 — more (m)
# hop the tree by number — 0 = pull unsloth/Qwen3-0.6B-GGUF (m = more, q = quit): 0
# → the normal pull flow: file listing, advisories, size confirmation
```

Discovery is open-ended navigation, not a fixed number of steps: you
can hop the tree as long as you like, and the session ends only when
you pick the "pull this repo" line (which starts the normal pull) or
type `q`. Three stages, every step a numbered pick:

1. **Search** — the hub's own free-text results, passed through
   verbatim (the hub's relevance order — the tool never re-ranks).
   Each row shows hub facts: downloads, last-updated, and a `gated`
   marker where the repo needs accepted terms (`hf auth login` as
   usual). An empty result set exits 0 — refine the query and re-run.
2. **Model tree** — the picked repo's parents (repeated `base_model`
   hops; a renamed parent shows both ids, a dead one says "not found
   on the hub" — stale hub metadata is shown, never guessed around)
   and its derivative children grouped by relation (quantized /
   finetune / adapter / merge), hub-sorted by downloads. Sections are
   direction-labeled (up = parents, down = derivatives), a
   `your path:` breadcrumb shows the repos you've hopped through
   (hopping back to one pops the path), and `0` is always the
   pull-this-repo key — stable no matter how many pages you fetch. Pick a number to hop
   anywhere; both listings page with `m` and `b` (see below).
3. **Pull** — "pull this repo" first asks *how* to archive:
   `1 = pick files` (quant repos — choose your quant from the
   listing) or `2 = whole-repo snapshot` (originals/masters — the
   tree is the artifact, spec 0004 semantics). Then the exact `pull`
   flow: file listing (mode 1 only), advisories, then the size
   confirmation. The file listing pages the same way these frames do —
   a big quant repo opens on a directory roll-up with `f` to list every
   file, so the handoff out of `discover` no longer drops a 171-row
   wall on a terminal that cannot scroll back (spec 0018; see the pull
   section). There is no grouping question — the repo row you
   picked *is* the directory (ADR 0003), so hub metadata cannot name
   an archive directory at all, which is the spec 0006 invariant now
   held structurally rather than by a prompt. Once the confirmation
   passes, the pull prints
   the **resume-command hint** — the direct `llm-preserver pull …`
   line that reproduces this exact pull without re-driving the
   navigation (see the pull section). Only the `discover` invocation
   is in your shell history, so this line is the one record of the
   pull you assembled; interrupt the download with Ctrl-C and it
   reprints as the final line, ready to paste when you come back.

**Paging: one screen at a time, and numbers that stay put.** Both
listings show a single window of rows sized to your terminal, so a
frame never scrolls off the top — which matters on a console with
little or no scrollback (`screen`, a serial session, a CI log). Long
repo ids wrap, and the window counts that: a row too wide for your
terminal is charged the two lines it actually occupies, so the frame
fits the screen rather than the line count.

`m` shows the next window; `b` (`b = back a page`) steps back to the
window before, with no network call, and is offered only once there is
one. Hub fetches are decoupled from windows — one fetch feeds several
windows, and the buffer is topped up before a window would come up
short, so `m` never hands you a one-row frame. The footer says where
you are: `showing 21-39 of 39 — more (m)` means picks 21 through 39
are on screen, 39 numbers have been handed out so far, and there is
more to come. Everything counted there is typeable — the footer never
advertises a number the prompt would refuse. Step back and the count
stays at the furthest you have seen (`showing 1-20 of 39 — more (m) ·
back (b)`). At the end of the listing `m` is simply withdrawn from the
footer and the prompt; if a window was already open when the rows ran
out, `m` answers `no further rows on the hub` rather than reprinting
the frame.

A pick number, once shown, names the same repo for the rest of that
listing — paging never renumbers what you already read, so a number
you noted before pressing `m` is still safe to type afterwards. (A
number that has scrolled off still works; one that was fetched but
never displayed does not, because you cannot have read it.) The cost
of that guarantee is visible and deliberate: a relation's section
label reappears when a later page brings more of it (`quantized
versions:` a second time), and a window that opens mid-section says
`quantized versions (continued):`. That is an honest description of
what was fetched, not a duplicate. When output is piped rather than
shown on a terminal, the window is a fixed 20-line budget and rows are
never wrap-adjusted, so runs stay byte-identical.

`--plan` makes the final pull the dry run (verify, then re-run for
real); `--verbose` and `--hf-logging` as in `pull`. `--progress` passes
through to the pull (see "Agent-driven pulls" above), and the resume
hint replays it. `--max-rate` (and `LLM_PRESERVER_MAX_RATE`) works the
same way: it caps the pull that discover hands off to and rides along
in the resume hint. Failures map to the same exit codes
as `pull` (network 3, hub-side 4). Discovery is deliberately
interactive-only: scripts already have exact repo ids, `--include`,
`--yes`, and `--plan`. The tool shows facts and takes your picks — it
never recommends, scores, or auto-selects.

## sources — archive engine source repos

Weights are half of what runs a model; the inference engine that loads
them is the other half. `sources` keeps each engine's git repo inside
the archive as a bare repo, so the commit that worked can still be
cloned and rebuilt offline (ADR 0004, spec 0031).

```bash
uv run llm-preserver sources add https://github.com/ggml-org/llama.cpp ~/models   # declare + fetch
uv run llm-preserver sources sync ~/models                                        # refresh every declared repo
uv run llm-preserver sources pin https://github.com/ggml-org/llama.cpp <40-hex-sha> ~/models
uv run llm-preserver sources list ~/models                                        # offline inventory
```

The archive path comes last on every `sources` command, as everywhere
else, so `LLM_PRESERVER_ARCHIVE` works. No `sources` command prompts.

- **Requires `git` 2.32 or newer** on `PATH`. 2.32 is the release that
  added `GIT_CONFIG_GLOBAL`, which the tool uses to keep your own git
  config out of its calls. A missing git, or an older one (the message
  names the version found), is exit 3.
- **Plain git, no forge features.** The tool runs `git` and nothing
  else: no GitHub API, no `gh`, no release assets, no issues or pull
  requests, no LFS objects (ADR 0004 rule 3, as amended; deferred). A
  project wiki is a separate git repo, archived like any other:
  `sources add https://github.com/<owner>/<repo>.wiki.git`.
- **Public repos over anonymous HTTPS only.** The tool never stores,
  sends, or prints a credential.
- **Bare, never built.** Each repo lands at
  `sources/<host>/<owner>/<repo>.git` with every branch and tag and no
  working tree. To build, clone out of the archive with your own git
  (`git clone ~/models/sources/github.com/ggml-org/llama.cpp.git`).
  Building and checkouts are out of scope.

### URL rules

A source URL is `https://<host>/<owner>/<repo>`, optionally ending in
`.git` or `/`. The scheme and host are lowercased; owner and repo are
kept as written. The `.git` and plain forms name the same repo, so
adding one after the other is a no-op. The URL is stored as first
supplied.

Refused at exit 2, before any git runs:

- Any other scheme: `http`, `ssh`, scp-style `git@host:path`, `git`,
  `file`, `ext::`.
- Any `@` (userinfo, such as `https://user:token@host/...`). The
  refusal shows only the scheme and host, never the credential.
- A port, a query, or a fragment.
- Any path depth other than `<owner>/<repo>` (GitLab subgroups, a bare
  host), `.` or `..` segments, and characters outside letters, digits,
  `.`, `_`, and `-`.
- A URL that differs from a declared one only by letter case. A
  case-insensitive filesystem would see one directory for both.

### sources add

Declares the repo in `sources/sources.json` **and** fetches it, so one
command leaves it usable offline. `sync` is for later refreshes.

- **Nothing is written until the preflight passes.** `add` checks the
  archive, the URL, that a usable git exists, that any directory
  already at the layout path passes the repo-config check (below), and
  that a read-only `git ls-remote` answers for the URL. A typo, a
  missing repo, or an unreachable host fails there: no marker bump, no
  directory. GitHub answers a request for a repo that does not exist
  (or is private) with a credential request, so that case reads
  `could not read Username ... terminal prompts disabled`, exit 4.
- **Idempotent.** Re-adding a declared repo whose bare repo is on disk
  touches neither the network nor the archive: exit 0, `changed:
  false`.
- **Fetch first, declare last.** An `add` interrupted mid-fetch leaves
  a repo directory that `sources.json` does not list. `list` and
  `verify` report it; re-running the same `add` finishes the job.
- The first write under `sources/` raises the archive marker from 2 to
  3 (see [init](#init--create-an-archive)). A marker-1 archive is
  refused at exit 1 with `migrate` in `next`.
- Progress is a start and an end line per fetch on stderr, not
  streamed transfer progress. A large first fetch is quiet for a while.

### sources sync

Fetches every declared repo, or only those named by `--url`
(repeatable; the `.git` form matches too). An undeclared `--url` is
refused at exit 2, with `sources add` in `next`, before anything is
fetched.

- **No pruning.** A branch or tag deleted upstream stays in the
  archive. Branches and tags are force-updated to where upstream points
  them now, so a force-pushed branch moves; only **pinned** commits are
  guaranteed to survive an upstream rewrite.
- **The tool's own refs are out of reach.** Fetches cover only
  `refs/heads/*` and `refs/tags/*`. Pins live under
  `refs/llm-preserver/`, which no upstream branch or tag, in any letter
  case, can reach.
- **What moved.** Each repo's result lists every ref the fetch created
  or moved as `{ref, old, new}` with full refnames; `old` is `null` for
  a new ref. Human output prints `refs/heads/master  (new) -> <sha>`.
- **Partial failure.** A failing repo is listed with its `error`, and
  the rest still sync. The exit code is the first failing repo's. A
  declared repo whose bare repo is missing fails at exit 1 (re-run
  `sources add`). If a fetch succeeded but its `last_synced_at` could
  not be written, the repo keeps its `moved` list and reports
  `stamp_error` separately.
- **A failed sync is recorded** (spec 0034). The repo's `sources.json`
  entry gets `last_sync_failure: {at, error, exit_code}`: when, the
  error as the run reported it (credentials redacted, one line, at
  most 500 characters), and the exit code. `status`, `sources list`,
  and `show <url>` then say the sync failed instead of showing only
  the last success. Recorded: a missing bare repo, the
  [repo-config check](#the-repo-config-check), and fetch errors or
  timeouts. Not recorded: a repo another run holds (exit 3; it says
  nothing about the upstream, and the other run records its own
  outcome), a hand-edited entry the tool refuses (a path or URL that
  does not match), and anything under `--plan`. A later successful
  sync, an `add` that re-fetches the repo, or a pin's successful fetch
  of it clears the record. If the record itself cannot be written, the
  repo keeps its error and exit code and reports `record_error`, and
  the text output says `the failure was not recorded`. `stamp_error`
  keeps its one meaning: the fetch succeeded but its `last_synced_at`
  was not written.
- **Fetches stay packed.** Every fetch the tool runs (`add`, `sync`,
  and a pin's submodule fetch) passes `-c fetch.unpackLimit=1`, so
  even a small fetch is stored as one pack file instead of many loose
  object files. Nothing is written to the repo's config. Each fetch
  that brings new objects adds one pack; the tool never repacks or
  runs `git gc`.
- **Slow links.** A network call is aborted when the transfer stays
  below 1 KB/s for 5 minutes, so a large repo on a slow link can still
  complete. A stalled fetch fails that repo at exit 4, with git's own
  message (curl's "Operation too slow"). Only the 24-hour hard cap on
  any one git call exits 3.
- An archive with no sources declared exits 0 (`nothing to sync`) and
  writes nothing.

A nightly cron line. cron mails or logs on a non-zero exit, and the
envelope in the log says which repo failed and why:

```cron
# refresh every engine source at 03:15; envelope and stderr events to a log
15 3 * * * /path/to/llm-preserver sources sync /path/to/archive --json >> /path/to/sources-sync.log 2>&1
```

### sources pin

```bash
uv run llm-preserver sources pin https://github.com/<owner>/<repo> <40-hex-sha> ~/models
```

Creates `refs/llm-preserver/pinned/<sha>` in the repo's bare repo.
That ref is outside both fetch refspecs, so no upstream rewrite,
deletion, or force-push can move or remove it, and the tool never runs
`git gc`. Use it to hold a commit known to work, with or without a
model attached.

- **Exact commits only.** The URL must be declared (else exit 2 with
  `sources add` in `next`). The SHA must be a full 40-hex SHA, in
  either case (stored lowercase); an abbreviated SHA, a branch, or a
  tag is refused at exit 2. So is the full id of an annotated tag
  object: the refusal names the commit the tag points to, to pin
  instead. The commit must already be in the archived copy; if not,
  exit 2 with the `sources sync --url` that would fetch it in `next`.
- **Submodules are followed.** `pin` reads `.gitmodules` at that
  commit. For each submodule (a gitlink in the tree), it resolves a
  relative URL (`../ggml.git`) against the parent's declared URL. A
  submodule repo not yet declared is checked with `ls-remote`,
  fetched, and declared, like `add`, so it shows up in `sources list`.
  A declared one is fetched only when it lacks the commit. The
  submodule commit is then pinned in its own repo, and its own
  submodules are followed in turn, to any depth (the walk is not
  recursive, so a deep chain cannot exhaust Python's stack).
- **No fan-out cap.** A pin follows every submodule, however many
  there are, and fetches each submodule repo it does not hold yet. Run
  `pin --plan` first to see the direct links and which repos it would
  fetch.
- **Unfetchable links are listed, never worked around.** Each link the
  tool cannot follow is listed by path, URL (userinfo redacted), SHA,
  and reason: a non-HTTPS URL (scp-style `git@`, `ssh`, `http`, `git`,
  `file`, `ext::`), an HTTPS URL the [URL rules](#url-rules) refuse, a
  gitlink with no `.gitmodules` entry, a `.gitmodules` git cannot
  parse, a fetch that failed, a commit upstream no longer has, or a
  gitlink naming an annotated tag object instead of a commit, a
  submodule repo another run holds (its claim), or one that fails the
  [repo-config check](#the-repo-config-check). Such a URL is never
  rewritten or fetched by another route.
- **Letter case is not folded.** A submodule URL that differs from a
  declared source only in letter case (`../GGML.git` beside a declared
  `.../ggml.git`) is listed as unfetchable, with a reason naming the
  declared source. The tool does not assume a host is
  case-insensitive, and a case-insensitive filesystem would see one
  directory for both. If upstream's `.gitmodules` spells the URL that
  way, pin the submodule commit in the declared repo yourself.
- **A partial closure keeps its pins and exits with its most severe
  fault.** `complete` is `false`, and every pin already made stays.
  The exit code is 5 when a submodule repo failed the repo-config
  check, else 3 when a submodule repo's claim is held (or another
  local-environment fault, such as an unreachable host), else 4 (an
  upstream failure). The envelope's `fault_domain` follows that code.
- **`--plan` predicts, it never fails.** It refuses a bad request
  exactly as a pin does (exit 2: a SHA that is not a full SHA, an
  undeclared URL, an unfetched commit, an annotated tag object's id).
  Otherwise it exits 0, even when it finds links a pin would not
  fetch: those are listed as unfetchable with `complete: false`. That
  includes a gitlink naming a tag object the archive already holds.
- **Re-pinning is idempotent.** It re-walks the closure and fetches
  only what is missing. Existing pins report `created: false`. It
  exits 0 only when the whole closure is complete, so re-running after
  a network fault finishes the job.
- There is no unpin and no `sources remove`; either would get its own
  spec held to `remove`'s safety bar.

### sources list

Reports each declared repo's URL, absolute path, `added_at` and
`last_synced_at` (ISO-8601 UTC; `add` counts as a sync), the recorded
sync failure (the text appends `sync failed: <at>` to the `last
synced:` line when the failure is newer than the last success;
`--json` carries `last_sync_failure` whenever it is set), on-disk size
(regular files, symlinks not followed), and its pins with their
submodule links and unresolved links, as `sources.json` stores them.
Every timestamp, the pins' `pinned_at` included, is written in the
same `...Z` form. It reads `sources.json` and the disk only; it never
contacts the network.

The human text prints, under each repo, one line per pin and, under
the pin, its direct submodule links (`url @ sha`) and the links it
could not follow (`path -> url @ sha: reason`). Each linked repo lists
its own pin, so the full closure is read by following the links:

```text
https://github.com/acme/engine
  path: /archive/sources/github.com/acme/engine.git
  added: 2026-12-10T09:00:00Z  last synced: 2026-12-10T09:04:12Z  sync failed: 2026-12-11T03:15:02Z
  size: 48.2 MB (50540544 bytes)
  pins: 1
    3f1c...e9  pinned 2026-12-10T09:05:00Z
      submodule: https://github.com/acme/ggml @ 9a2b...41
      unresolved: legacy -> http://example.com/acme/legacy @ cdcd...cd: a http URL; only anonymous https:// sources are fetched
```

Any `sources/<host>/<owner>/<repo>.git` directory that `sources.json`
does not declare is listed as `undeclared` (an interrupted `add`
leaves one) and never deleted.

### Using an archived source

Each source is a **bare** repo: git's complete history and objects,
with no checked-out files. `git status` inside one says it needs a work
tree; that is expected. Its `HEAD` names the upstream's default branch,
so plain `git log` works there. `HEAD` is set after every fetch (`add`,
`sync`, and the submodule fetches of `pin`); a repo added before this
was fixed is repaired by its next real `sync` (`sync --plan` fetches
nothing, so it repairs nothing).

Reading in place is always safe:

```bash
cd <archive>/sources/github.com/ggml-org/llama.cpp.git
git log --oneline                           # the default branch
git branch -a; git tag                      # everything fetched
git for-each-ref refs/llm-preserver/pinned  # your pins
git show <40-hex-sha>:README.md            # a file at a commit, no checkout
```

To build or run a version, **clone it out** of the archive. No network
is needed. Pins are not on any branch, so fetch them by name:

```bash
git clone --no-checkout <archive>/sources/github.com/ggml-org/llama.cpp.git ~/src/llama.cpp
cd ~/src/llama.cpp
git fetch origin 'refs/llm-preserver/pinned/*:refs/pinned/*'
git checkout <40-hex-sha>
```

The clone is an ordinary repo whose `origin` is the archive.

Do not write inside an archived repo: `git config`, `git remote add`,
`git worktree add`, or `git fetch` there either add config, which makes
the tool refuse that repo (see the repo-config check below), or write
files into the archive. Clone out instead.

### `--json`, `--plan`, and agents

Every `sources` command takes `--json` (ADR 0005). It then writes
exactly one envelope to stdout:

```json
{"schema": "llm-preserver.sources.add/1", "ok": true, "exit_code": 0,
 "fault_domain": "success",
 "message": "https://github.com/octocat/Hello-World is already declared; nothing changed ('sources sync' refreshes it)",
 "data": {"url": "https://github.com/octocat/Hello-World",
          "path": "/Users/you/models/sources/github.com/octocat/Hello-World.git",
          "changed": false, "plan": false},
 "next": []}
```

(Shown wrapped; the real envelope is one line.)

| Field | Meaning |
| --- | --- |
| `schema` | `llm-preserver.sources.<add\|sync\|pin\|list>/1` |
| `ok` | `true` exactly when `exit_code` is 0 |
| `exit_code` | The process exit code; the same with or without `--json` |
| `fault_domain` | The exit code's domain (table below) |
| `message` | The one-line summary a human sees |
| `data` | Per command: add `{url, path, changed, plan}`; sync `{repos: [{url, path, moved: [{ref, old, new}], error, stamp_error, record_error}], plan}` (`stamp_error`: a successful fetch's time not written; `record_error`: a failure not written, spec 0034); pin `{url, sha, pinned: [{url, sha, created}], unfetchable: [{path, url, sha, reason}], complete, plan}`; list `{sources: [{url, path, added_at, last_synced_at, last_sync_failure, size_bytes, pins}], undeclared}` (`last_sync_failure` is `{at, error, exit_code}` or `null`, spec 0034). `data` is `{}` on a refusal |
| `next` | Follow-up or recovery commands as `{argv, shell, why}`. Run `argv` as is; `shell` is the quoted, pasteable form |

Progress goes to stderr as JSON lines, one object each:
`{"event": "fetch-start", "url": ..., "path": ...}` and `fetch-end`
(sync's carries `moved`, a count). Without `--json`, the message goes
to stdout (stderr with an `error:` prefix on failure), followed by
detail lines and `next:` lines. Every string in either rendering is
scrubbed of URL userinfo. One gap: a usage error the CLI framework
catches (a missing argument, an unknown flag) exits 2 with the
framework's text and no envelope.

`add`, `sync`, and `pin` take `--plan`. It writes nothing (no claim,
no marker, no `sources.json`) and fetches no objects:

- `add --plan` needs no network. It reports the path the repo would
  land at, or that the repo is already declared.
- `sync --plan` runs a read-only `git ls-remote` per repo and lists
  the refs that would move.
- `pin --plan` checks the same refusals and reports the closure as far
  as it is already on disk. A submodule commit not fetched yet is
  listed as one it would pin, but its own submodules cannot be seen
  until it is fetched. Links it would not follow are listed as
  unfetchable (`complete: false`), and the plan still exits 0.

### Concurrency

`add`, `sync`, and `pin` claim each repo they write with the same
marker `pull` uses ([Running pulls in parallel](#running-pulls-in-parallel)),
kept inside the bare repo as `.llm-preserver-pull.json`. A second run
on the same repo is refused at exit 3 with a message that names the
activity ("another sync of ... is in progress"). Runs on different
repos proceed side by side. Every change to `sources.json` holds a
short claim of its own (`sources/.llm-preserver-pull.json`), so two
`add`s of different repos cannot lose an entry; because that claim is
held for milliseconds, a held one is retried for about 5 seconds
before the command gives up at exit 3. Stale claims follow the `pull`
rules: same host, dead pid, cleared automatically; another host, left
for a human.

### The repo-config check

Before any git call on an existing bare repo, the tool reads its
`config` and allows only the keys the tool itself writes (the ones
`git init` writes, plus `gc.auto=0` and `fetch.prune=false`). An
`objects/info/alternates` file is refused too. Anything else means the
repo was changed outside the tool, and the command refuses at **exit 5**
naming the key but never its value, for example `remote.*.url` or
`url.*.insteadof`. `verify` reports the same.

So read-only git on an archived repo is fine (`git log`, `git show`,
`git clone` out of it), but a plain git command that adds config to
it (`git remote add`, `git config <key> <value>`) makes the tool refuse that repo
from then on. Undo the change by hand, or move the repo aside and
re-run `sources add`. Clone out of the archive and work in the clone.

The tool treats the archive itself as trusted. These protections guard
against untrusted upstream data (servers, ref names, `.gitmodules`) and
accidents, not against someone with write access to `sources/`.

Every git call also runs with a scrubbed environment: no user or system
git config, no terminal prompt, `HOME` pointed at a path that cannot
exist, only HTTPS allowed, and only the proxy and CA variables
(`HTTPS_PROXY`, `https_proxy`, `NO_PROXY`, `no_proxy`,
`SSL_CERT_FILE`, `GIT_SSL_CAINFO`) passed through. A proxy or custom CA
set that way keeps working; a credential helper or `url.*.insteadOf`
in your `~/.gitconfig` is ignored.

### Exit codes (sources)

| Code | Domain | Cause |
| --- | --- | --- |
| 0 | success | added, synced, pinned with a complete closure, or listed; also an idempotent re-run that changed nothing, and any `--plan` that found nothing to refuse (a `pin --plan` with unfetchable links included) |
| 1 | archive/usage | path is not an archive; a marker the write gate refuses (or, for `list`, the read gate); a marker-1 archive (`migrate` in `next`); `sources.json` unreadable, invalid, or with a newer `schema_version` ("upgrade llm-preserver", never reported as corrupt); a symlinked directory under `sources/`; a declared repo whose bare repo is missing (re-run `sources add`); a `sources.json` entry whose URL does not match its path; git refusing to create the bare repo or write a pin ref, or a marker that could not be written |
| 2 | user input | a refused URL ([URL rules](#url-rules)); a case collision; an undeclared `--url` or `pin` URL; a SHA that is not a full 40-hex SHA or not yet fetched; CLI framework usage errors |
| 3 | local environment | git missing or older than 2.32; a host never reached (DNS failure, connection refused or timed out); the 24-hour hard cap; a repo claimed by another run, or the `sources.json` claim still held after the retries; `sources.json` or another archive path that could not be written; a `pin` whose closure is incomplete because a submodule repo's claim is held or its host was never reached (and no submodule repo failed the repo-config check) |
| 4 | hub-side (here: the git server) | a fetch or `ls-remote` that failed otherwise (no such repo, a private repo, a server error, a transfer stalled below 1 KB/s for 5 minutes); a `pin` whose submodule closure is incomplete for upstream reasons only |
| 5 | integrity | a bare repo changed outside the tool: a config key outside the allowlist, an `objects/info/alternates` file, a missing or symlinked `config`; also a `pin` whose closure reached such a submodule repo (the link is listed as unfetchable) |
| 130 | interrupted | Ctrl-C; git's process group is stopped and every claim released |
| 129 / 143 | terminated | SIGHUP / SIGTERM; the same unwind as Ctrl-C |

`sync` reports per repo and exits with the first failing repo's code.

`status` lists every declared source with its pin count and how many
pairings use it, and `show <source URL>` lists its pins and the
pairings on each (see [pair](#pair--record-which-engine-commit-ran-which-model-files)).
`migrate --to` copies hub models only (see
[migrate](#migrate--convert-an-archive-to-one-directory-per-source-repo)).

## pair — record which engine commit ran which model files

A model file is only runnable with an engine that can load it, and
engines change. A **pairing** records one working route: the engine
commit (plus any dependency commits) that ran a set of archived model
files, with the launch line used. Once recorded, an archived model can
be rebuilt and run after the engine has moved on, from the archive
alone (ADR 0004, spec 0033). The human or the owner's agent declares a
pairing; the tool checks it and never chooses an engine, a commit, or
a launch line. A model you made and archived with
[`admit`](#admit--archive-a-model-you-made-with-its-recipe) is paired
the same way, under its `@NAMESPACE/NAME` id (spec 0037).

A new pairing is **`recorded`**: someone said this route ran.
[`pair test`](#pair-test) turns the claim into evidence: it runs a
declared test script once with the network denied, and a pairing with
at least one passing result is **`proven`** (spec 0035).

```bash
uv run llm-preserver pair add acme/tiny-chat-GGUF \
  --engine https://github.com/ggml-org/llama.cpp --commit <40-hex-sha> \
  --file gguf/tiny-chat-Q4_K_M.gguf:primary \
  --file gguf/mmproj-F16.gguf:projector \
  --launch-file ./launch.sh \
  --note "1x 24GB GPU, CUDA 12.x" ~/models
uv run llm-preserver pair list acme/tiny-chat-GGUF ~/models
uv run llm-preserver pair test acme/tiny-chat-GGUF/2026-12-11-llama.cpp \
  --script ./llama-server-test.sh --prompt "The capital of France is" \
  --expect-contains Paris ~/models
```

Like `sources`, every `pair` command takes the archive path last
(`LLM_PRESERVER_ARCHIVE` works), never prompts, and supports `--json`.
A pairing is recorded only against things already in the archive: the
model files must be archived, and the engine and every dependency must
be declared with `sources add` and hold the commit.

### pair add

`pair add MODEL_ID --engine URL --commit SHA --file PATH:ROLE ...
[--depends URL@SHA ...] [--launch TEXT | --launch-file FILE]
[--note TEXT] [ARCHIVE] [--json] [--plan]`

| Flag | Meaning |
| --- | --- |
| `MODEL_ID` | The primary file's model id: a hub id `OWNER/REPO`, or an admitted produced id `@NAMESPACE/NAME`. The pairing is filed under it. |
| `--engine URL` | The engine's declared source URL ([URL rules](#url-rules)). Required. |
| `--commit SHA` | The engine commit: a full 40-hex SHA, already fetched. Required. |
| `--file PATH:ROLE` | An archived file and its role; repeatable. `PATH` is the archived path `show` lists (`gguf/...`); within a produced `MODEL_ID` it is `v<N>/PATH`, the version and then the path `show` lists under it (`v1/gguf/...`). A file of another archived model is named in full: `OWNER/REPO/PATH:ROLE` for a hub file, `@NAMESPACE/NAME/v<N>/PATH:ROLE` for a produced one. Roles: `primary`, `projector`, `draft`, `adapter`, `encoder`, `vae`, `other`. Exactly one `primary`, and it must belong to `MODEL_ID`. |
| `--depends URL@SHA` | A dependency's declared source URL and full commit SHA; repeatable. For a helper repo the engine needs that is not one of its submodules. |
| `--launch TEXT` | The launch line, stored verbatim, never parsed or rewritten. |
| `--launch-file FILE` | Read the launch line from a file instead: its bytes are stored verbatim, minus one trailing newline. Use it for anything with quotes or `$VARS`, which are easy to mangle as one argv string. UTF-8, at most 1 MiB. Giving both flags is refused. |
| `--note TEXT` | Free text stored verbatim beside the launch line, for what a later rebuild needs and the tool does not record: GPUs, driver, CUDA version, container image. Never parsed. |
| `--plan` | Run every check and report the pairing that would be written; write and fetch nothing. |
| `--json` | Write one envelope to stdout ([below](#--json-and-exit-codes-pair)). |

`--file` splits at the last `:` and `--depends` at the last `@`. A
path that is in `MODEL_ID`'s record belongs to `MODEL_ID`; otherwise
its first two segments are read as a companion model id (or, for a
path starting with `@`, its first three as a produced version). A path
both readings resolve is refused as ambiguous: inside a produced id,
`v1/x/y` could also name the hub repo `v1/x`.

**Checked before anything is stored, all at once.** Every input is
checked, and a refusal lists every problem in one run, each naming the
argument it concerns. Nothing is written on a refusal.

- Each model file must be in its model's record **with a SHA-256**
  (the pin a pairing stores; a file the record does not hash is
  refused, and `show MODEL_ID` lists which files have one) and on disk as a regular file whose size
  matches the record. Size, not a re-hash, is checked here: hashing a
  large model on every `pair add` would make the command unusable, so
  hashing stays with `verify`.
- A file of a produced version is checked the same way, plus its
  version: the version must exist with a readable record and a
  readable recipe, and the recipe must still hash to the SHA-256 the
  version's record pins (the recipe is small, so it is re-hashed). An
  unknown version, a file not in the version's record, or one the
  record does not hash is refused at exit 2. A file that drifted on
  disk (missing, not a regular file, or of another size) or a recipe
  that no longer hashes to its pin is refused at exit 5. A version
  whose record or recipe needs a newer reader stops the run at exit 1
  ("upgrade llm-preserver").
- The same file named twice (also through its full
  `OWNER/REPO/PATH` or `@NAMESPACE/NAME/v<N>/PATH` target), the same
  commit named twice, a missing or second `primary`, and an unknown
  role are refused. One pairing may hold files of two versions of the
  same produced id.
- **Model ids must match the archive's spelling.** On a
  case-insensitive filesystem, `ACME/Tiny-Chat` would open
  `acme/tiny-chat`; the tool refuses it and names the archived
  spelling, so every stored id resolves on every host. A produced
  `MODEL_ID` must be admitted and spelled as the archive spells it.
- The engine and each dependency must be a declared source (else `sources
  add` in `next`), the SHA a full 40-hex SHA (not an abbreviation, a
  branch, or a tag; an annotated tag object's id is refused with the
  commit to use instead), and the commit already in the archived copy
  (else `sources sync --url` in `next`).
- The launch line and the note pass the [secret scan](#the-secret-scan).

A local derivative (spec 0032) is an archived model and can be paired
under its own id.

**Pairing a produced version** (spec 0037). A model you made and
archived with [`admit`](#admit--archive-a-model-you-made-with-its-recipe)
is paired under its `@NAMESPACE/NAME` id. Its files are named by
version, so the pairing says exactly which version ran:

```bash
uv run llm-preserver pair add @acme/tiny-chat-q4 \
  --engine https://github.com/ggml-org/llama.cpp --commit <40-hex-sha> \
  --file v1/gguf/tiny-chat-Q4_K_M.gguf:primary \
  --file acme/tiny-chat-GGUF/gguf/mmproj-F16.gguf:projector \
  --launch-file ./launch.sh ~/models
```

A hub `MODEL_ID` may pair a produced companion the same way
(`--file @acme/tiny-chat-q4/v1/gguf/tiny-chat-Q4_K_M.gguf:draft`), and
a produced `MODEL_ID` a hub companion, as above. Each produced file is
stored with two pins: the file's SHA-256 and its version's recipe
SHA-256 (see [Where a pairing lives](#where-a-pairing-lives)). The
version pin is part of what makes two pairings the same route, so an
identical re-run is still a no-op. `--plan` shows the version pins
that would be written: after the file lines, one
`version: @NAMESPACE/NAME/v<N> @ <recipe-sha256>` line per version the
pairing uses (the recorded run prints the same lines; a pairing of hub
files only has none).

**Then the commits are pinned.** The engine and each dependency are
pinned with their submodule closure exactly as
[`sources pin`](#sources-pin) does, which can fetch submodule repos
over the network. Then the pairing directory is written in one step
(assembled in a `.tmp-<pid>` directory, then renamed), so an
interrupted run leaves no partial pairing.

- **Re-running is safe.** A `pair add` whose content matches an
  existing pairing of the same model (files and roles, each produced
  file's version pin, commits, launch line, note; the order of `--file` and `--depends` does not matter)
  returns that pairing with `already_recorded: true` and writes
  nothing new. It still re-walks the pins, so a re-run completes an
  incomplete closure. Different content on the same day and engine
  gets the next `-N`.
- **A partial closure still records the pairing.** If a submodule
  link cannot be followed, the pairing is written anyway, each link is
  listed as `unfetchable`, `complete` is `false`, and the run exits
  with `sources pin`'s partial code (5, then 3, then 4) with
  `sources pin` in `next`. `status`, `pair list`, and `verify` show
  such a pairing as `closure incomplete`.
- `--plan` exits 0 when nothing is refused, even when the closure
  would be incomplete (as `pin --plan` does).

**A pairing is never changed afterwards.** There is no `pair edit`
and no `pair remove`. A pairing is the record of what ran; editing it
would make that record say something that never happened. A changed
route (a new commit, other flags) is a new dated pairing beside the
old one. Retiring a pairing is a later spec; until then, a pairing and
the model files it references stay (see [remove](#remove--delete-a-model-or-some-of-its-files-from-the-archive)).
Because nothing can be removed, check the launch line and note before
recording: the secret scan is a backstop, not a review.

#### Naming only some shards of a set

A weight split into shards needs one `--file` per shard. When a pairing
names some shards of a set and not the others, `pair add` says so, with
`--plan` too (spec 0042):

```text
  advisory: names 8 of 9 shards of acme/big-GGUF/gguf/Q8/big-Q8-*.gguf; not named: 8 (archived)
  advisory: names 2 of 5 shards of other/tables-GGUF/gguf/XS/tables-*.gguf; not named: 1-3 (not archived)
```

The pairing is still recorded and the exit code does not change, because
leaving a shard out can be right: an engine may read that data from
another repo. The tool cannot tell which it is. **Say why in `--note`.**
Without a note, one more advisory asks for it. Run `--plan` first: once
recorded, a pairing cannot be changed, and adding the reason then means a
second pairing beside the first.

`show` and [`verify`](#pairings) print the same line for an existing
pairing, worked out from the records each time. [`remove`](#remove--delete-a-model-or-some-of-its-files-from-the-archive)
refuses to delete an archived shard that such a pairing leaves out.
[`pair test`](#pair-test) does not catch an omission: its sandbox mounts
the whole archive, so an engine that opens the other shards by name finds
them.

The note also answers the question from the other side. When a record holds
only part of a set, [`show` and `verify`](#incomplete-shard-sets) name the
pairing that uses that part, and `show` prints its note (spec 0043).

### The secret scan

A pairing is permanent, so a token pasted into a launch line or note
would stay in the archive for good. `pair add` scans `--launch`,
`--launch-file`'s text, and `--note` before anything is written. It
scans nothing else: model files, records, and source repos are not
scanned. A hit refuses the whole pairing at exit 2, naming the input
and the line number, never the matched value:

```text
error: refusing the pairing: 1 problem(s)
  --launch: line 3: looks like a Hugging Face token; remove it and run again (there is no override, and a recorded pairing can never be edited)
```

There is **no override flag**. A false positive is fixed by editing
the input, for example by replacing the value with a `$VAR` reference.

The text is read as a shell would: backslash-newline continuations are
joined and quoting is removed, so `'hf_'"abc..."` reads as one value.
The scan covers high-confidence shapes only:

- Token formats by prefix: Hugging Face (`hf_`, `hf_oauth_`,
  `api_org_`), GitHub (`ghp_`, `gho_`, `ghu_`, `ghs_`, `ghr_`,
  `github_pat_`), OpenAI (`sk-proj-`, `sk-svcacct-`, `sk-admin-`, and
  the legacy marker form), Anthropic (`sk-ant-api...`,
  `sk-ant-admin...`), and AWS access key ids (`AKIA`, `ASIA`, and
  related prefixes).
- A PEM private key block (`-----BEGIN ... PRIVATE KEY-----`).
- `Authorization: Bearer <value>`.
- A key that **is** a secret name, assigned a non-trivial value, in
  `KEY=VALUE`, `--flag=VALUE`, or `--flag VALUE` form (`export` and
  `docker run -e` lines included). A secret name ends in `token`,
  `secret`, `apikey`, `password`, `passwd`, `pass`, or `passphrase`,
  or in `api key`, `secret key`, or `access key` as two segments:
  `HF_TOKEN`, `--api-key`, `client_secret`, `DB_PASSWORD`. A key that
  only contains the word is not one: `--tokenizer`, `--max-tokens`.
  A non-trivial value is at least 16 characters of
  `[A-Za-z0-9._~+/=-]` holding both a letter and a digit. `$VAR` and
  `${VAR}` are references, not values; a default
  (`${VAR:-value}`) is judged by its literal value.

**What it does not catch.** It is a guard against pasting a token, not
a credential detector. Among the things it misses:

- Credentials in a URL's userinfo (`https://user:pass@host/...`).
- `Authorization: Basic ...` headers and `curl -u user:pass`.
- YAML or JSON colon forms (`api_key: value`, `"api_key": "value"`)
  and exec-form lists (`["--api-key", "value"]`).
- A password shorter than 16 characters, or one with no digit.
- A secret value under a key that is not a secret name
  (`TOK=${HF_TOKEN:-value}`), and token formats not listed above.
- Anything in the model files themselves.

### Where a pairing lives

```text
pairings/
  <owner>/<repo>/                   # the primary file's model id
    2026-12-11-llama.cpp/           # <YYYY-MM-DD>-<engine>, UTC date
      pairing.json                  # the source of truth (schema_version 1 or 2)
      PAIRING.md                    # generated from pairing.json; never read back
      tests/                        # pair test results; absent until the first test
        20261211T093000Z.json       # one file per run, pass or fail
    2026-12-11-llama.cpp-2/         # different content, same day and engine
  @<namespace>/<name>/              # a produced primary's id (spec 0037)
    2026-12-12-llama.cpp/           # the same shape; no v<N>/ level
```

A pairing whose primary is a produced file is filed under
`pairings/@NAMESPACE/NAME/`, the same two levels as a hub id. The
version is not a directory level: it lives in the pins, so one pairing
may name files of two versions.

**`pairing.json` schema 2 only when needed.** A pairing that holds at
least one produced file (as primary or companion) is written with
`schema_version` 2 and `min_reader_version` 2, and each produced file
carries a `version` pin. A pairing of hub files only is still written
as schema 1, byte for byte as before spec 0037, so older tools keep
reading it.

**Upgrade every host before the first produced pairing.** A tool at
0.3.0 or earlier reads a schema-2 `pairing.json` as newer, never as
corrupt (spec 0034's rule). On such a host `verify` then exits 1, and
removing a hub model or its files fails closed (exit 1) because it
cannot prove a file unreferenced. But a 0.3.0 `remove @NAMESPACE/NAME
--version N` does not read `pairings/` at all: it would delete a
version a pairing uses. Upgrade every host that shares the archive to
0.4.0 or later before recording the first pairing of a produced
version.

`<engine>` is the engine source repo's name (`llama.cpp`,
`exllamav3`). `pairing.json` is described in
[`data-structures.md`](data-structures.md#pairings-pairings). Reverse
links (which pairings use this model, this source) are never stored;
`status`, `show`, `remove`, and `verify` derive them by reading
`pairings/`. A pairing's state (`recorded` or `proven`) is derived the
same way, from its `tests/`. The tool never deletes anything under
`pairings/`, and `migrate --to` does not copy it.

### pair list

`pair list [MODEL_ID] [ARCHIVE] [--json]` reads `pairings/` and never
contacts the network. With no `MODEL_ID` it lists every pairing, hub
and produced. `MODEL_ID` (`OWNER/REPO` or `@NAMESPACE/NAME`) lists the
pairings filed under that id; a pairing that only uses one of its
files as a companion is filed under another id and is not listed
(`show` lists those). Each pairing prints its model id, pairing id,
and state, then its engine, dependencies, files by role, and launch
line:

```text
1 pairing(s) for acme/tiny-chat-GGUF
acme/tiny-chat-GGUF  2026-12-11-llama.cpp  proven
  last test: pass 2026-12-11 (1 result)
  engine: https://github.com/ggml-org/llama.cpp @ <40-hex-sha>
  primary: acme/tiny-chat-GGUF/gguf/tiny-chat-Q4_K_M.gguf
  projector: acme/tiny-chat-GGUF/gguf/mmproj-F16.gguf
  launch: llama-server -m ... --port 8080
  note: 1x 24GB GPU, CUDA 12.x
```

- The `note:` line follows `launch:` when the pairing has a note,
  printed on one line.
- The state is `proven` when any readable [`pair test`](#pair-test)
  result of the pairing passed, and `recorded` otherwise. A later
  failure does not undo `proven`. A pairing this tool cannot read is
  listed as `unreadable` or `newer` with the reason, never skipped.
- The `last test:` line follows the head line of every readable
  pairing: `last test: <outcome> <date> (<n> results)`, where the
  outcome and the UTC date are those of the newest result by start
  time and `<n>` counts the readable results, or `last test: none`.
  `, <n> unreadable` is added when some result files could not be read
  or need a newer tool; those count toward nothing, never as a
  failure.
- `closure incomplete` is appended when the engine's or a
  dependency's pin lacks its full submodule closure in `sources.json`.
  It is information, not a failure; re-run `sources pin` (or the same
  `pair add`) once the links can be fetched.
- **One positional argument is read as `MODEL_ID`, not as the
  archive.** `pair list ~/models` is refused at exit 2 with that
  explanation. To list every pairing in an archive, set
  `LLM_PRESERVER_ARCHIVE` and give no positional.

### pair test

`pair test (OWNER/REPO | @NAMESPACE/NAME)/PAIRING_ID --script FILE
--prompt TEXT (--expect-contains TEXT | --expect-regex PATTERN)
[--timeout SECONDS] [--plan] [--json] [ARCHIVE]`

A pairing says a route ran; `pair test` checks offline that a
declared script still answers, and records the result as evidence. It
runs a declared test script once with the
network denied. The script starts the engine, loads the pairing's
files from the archive, and answers a declared prompt. The tool checks
the script's stdout against one declared match rule and writes the
result, pass or fail, into the pairing's `tests/` directory. A pairing
with at least one passing result is `proven`; until then it is
`recorded`. The tool judges nothing beyond the match rule, and it does
not check which engine binary ran (see [What a pass shows](#what-a-pass-shows)).

| Flag | Meaning |
| --- | --- |
| `OWNER/REPO/PAIRING_ID` or `@NAMESPACE/NAME/PAIRING_ID` | The pairing's qualified id: the model it is filed under, then its id (`acme/tiny-chat-GGUF/2026-12-11-llama.cpp`, or `@acme/tiny-chat-q4/2026-12-12-llama.cpp` for a pairing filed under a produced id). An id beginning with `.` is refused (exit 2): a leftover `.tmp-` directory is not a pairing. `status` prints this form for a pairing filed under another model; `pair list` prints the model id and the pairing id. |
| `--script FILE` | The bash test script. Read once; UTF-8, not empty, at most 1 MiB (counted as read, so a pipe or `/dev/stdin` is capped too). Required. |
| `--prompt TEXT` | Passed to the script as `LLM_PRESERVER_PROMPT`. At most 64 KiB (it travels in an environment variable); empty is allowed. Required. |
| `--expect-contains TEXT` | Pass when stdout contains `TEXT` (case-sensitive substring). An empty `TEXT`, or one the prompt already contains, is refused at exit 2. |
| `--expect-regex PATTERN` | Pass when Python's `re.search` finds `PATTERN` in stdout. A pattern that does not compile, an empty one, or one that already matches the prompt is refused at exit 2. |
| `--timeout SECONDS` | Seconds before the run is stopped; a positive integer. Default 3600. |
| `--plan` | Run every check and the sandbox probe, then stop. Writes nothing, runs no script. |
| `--json` | Write one envelope to stdout ([below](#--json-and-exit-codes-pair)). |
| `ARCHIVE` | The archive root; falls back to `LLM_PRESERVER_ARCHIVE`. |

Exactly one `--expect-*` flag is required. The command never prompts.

**Checked before anything runs, all at once.** As with `pair add`, a
refusal lists every problem, each naming its input, and nothing runs:

- The pairing exists and its `pairing.json` can be read. A pairing a
  newer tool wrote stops the run at exit 1 ("upgrade llm-preserver").
- The script and prompt rules in the table above, one `--expect-*`
  flag, a pattern that compiles, and a positive `--timeout`.
- The match rule must tell an answer from an echo. An empty value
  matches any output, and a rule the prompt already meets (`TEXT` is
  in the prompt, or `PATTERN` matches it) passes on an engine that
  only prints the prompt back. Both are refused, naming the flag.
  Match on something only an answer contains: for the prompt "What is
  2 + 2? Reply as 'answer: N'.", `--expect-contains "answer: 4"` is
  accepted, while `--expect-regex "answer: \w"` is refused.
- The script text and the prompt pass the
  [secret scan](#the-secret-scan) `pair add` uses, because both are
  kept in the result for good. A hit names the input and line, never
  the value. Have the script read a credential from the environment
  or a file instead.
- Each model file the pairing lists is still in its model's record
  with the SHA-256 the pairing pins, and on disk as a regular file of
  its recorded size. A file a `pull --replace` changed since the
  pairing, or one missing or resized, is refused at exit 5 (5 wins
  over 2), with `verify` as the place to look further. Size, not a
  re-hash, is checked, as for `pair add`.
- Each produced file is checked as `verify` checks it: its version is
  still archived with a readable record, its recipe still hashes to
  the SHA-256 the pairing pins, and the file is in the version's
  record with the pinned SHA-256 and on disk at its recorded size. Any
  change (a version that is gone included) is refused at exit 5 naming
  the file's `@NAMESPACE/NAME/v<N>/PATH` target. A version whose record
  or recipe needs a newer reader stops the run at exit 1 ("upgrade
  llm-preserver"). The primary's path, which the script receives as
  `LLM_PRESERVER_PRIMARY`, is inside the version's directory.

The sandbox checks (platform, `bwrap`, the probe) run only when no
input problem was found, so one run never reports both 2 and 3. Faults
of the archive as a whole (not an archive, a marker the write gate
refuses) stop the run at once at exit 1.

**Free the GPUs first.** The test loads the model like any other run,
so it needs the memory the route's running service holds. Stop that
service before the test and start it again afterwards; the tool never
stops, starts, or frees anything. A service that loads models on
demand may hold nothing while idle: check the GPUs' memory use
(`nvidia-smi`) first, and stop only what holds the GPUs the test
needs.

### The test sandbox

`pair test` runs only on **Linux**, under
[bubblewrap](https://github.com/containers/bubblewrap) (`bwrap`).
`bwrap` is a prerequisite the tool does not install (on Debian and
Ubuntu, the `bubblewrap` package). On any other platform, without
`bwrap`, or when the sandbox cannot start, the command refuses at
exit 3 naming the cause, and nothing runs. The tool never runs the
script with the network up.

The run itself asks `bwrap` to report on a status pipe
(`--json-status-fd`). `bwrap` reports the script's exit code there
only when the script ran. If the sandbox fails to start after the
probe passed (a mount it cannot make, say), that report never comes: the run exits 3 with "the
sandbox did not start" and the end of `bwrap`'s error output, and
writes no result. A sandbox fault is never recorded as a failed test.

Inside the sandbox:

- **Only loopback.** A new network namespace holds no network
  interface but `lo`, which is up, so an engine can serve on
  `127.0.0.1` and the script can query it. The namespace has its own
  loopback, so a port the host's services use is free inside it. The
  script itself has no route out, but a host daemon it can reach still
  can: one not masked (an SSH ControlMaster socket, say) can carry
  work or traffic outside the sandbox. See the daemon limit under
  "Some host daemons are hidden", below.
- **The archive is read-only.** The archive root is bind-mounted
  read-only, so the script cannot write into the archive. An archive
  path that is a symlink is followed first: the real directory is the
  one bound. The tool
  writes the result file itself, outside the sandbox.
- **Some host daemons are hidden.** A script that asks a host daemon
  to run work would run that work outside the sandbox, with the
  network. Each of these that exists on the host is masked: a socket
  is covered by an empty file, a directory by an empty one.
  - Sockets at fixed paths: `/run/docker.sock`, `/var/run/docker.sock`,
    `/run/containerd/containerd.sock`, `/run/podman/podman.sock`,
    `/run/systemd/private`, `/run/dbus/system_bus_socket`,
    `/var/snap/lxd/common/lxd/unix.socket`, `/var/lib/lxd/unix.socket`,
    `/var/lib/incus/unix.socket`, `/run/libvirt/libvirt-sock`, and
    `/run/libvirt/libvirt-sock-ro`.
  - Sockets under `$XDG_RUNTIME_DIR` (default `/run/user/<uid>`):
    `docker.sock`, `podman/podman.sock`, `bus`, `systemd/private`, and
    `libvirt/libvirt-sock`.
  - Sockets named by the environment: a `unix:` socket in
    `DOCKER_HOST`, `CONTAINER_HOST`, `DBUS_SESSION_BUS_ADDRESS`, or
    `DBUS_SYSTEM_BUS_ADDRESS`, and the tmux server socket in `TMUX`
    (its first comma-separated field).
  - Directories: the tmux socket directory
    (`${TMUX_TMPDIR:-/tmp}/tmux-<uid>`), the screen socket directories
    (`/run/screen`, `/var/run/screen`, and `$SCREENDIR`), and the
    docker client configuration directory (`$DOCKER_CONFIG`, else
    `~/.docker`), whose contexts can point the client at another
    daemon.

  A path is masked only when it exists, and only by an absolute path.
  A command in the script that needs one of these (`docker run`,
  `podman run`, `lxc exec`, `incus exec`, `virsh`, `systemd-run`, a
  tmux or screen command) cannot reach its daemon, and the test fails
  with it. **Any other daemon the script can reach is not masked**:
  one listening on a socket path not listed here, or one the script
  can reach some other way, can still run work outside the sandbox.
  Keep the test script to the engine and the request.
- **Everything else is the caller's.** The filesystem, devices, user
  id, and environment are kept, so the GPUs, the driver, the engine
  build, and `/run` (which the NVIDIA driver's helpers use) are all
  visible.
- **Every process ends with the run.** The script runs in its own PID
  namespace and session, and the sandbox dies with the tool. When the
  run ends, by any route, every process the script started is ended,
  a backgrounded server included.

Before the script, the tool runs a probe in the same sandbox, with
the same status pipe. Unless `bwrap` reports the probe's exit code,
and the probe sees only `lo` and cannot connect to any masked socket,
the run is refused at exit 3. `--plan` runs the same probe.

**A route that runs its engine in a container cannot be tested as it
runs.** Starting the container goes through a host daemon, which the
sandbox hides on purpose. Test such a route with a script that runs
the engine built from the pairing's pinned commit, which the archive
holds under `sources/`.

### Writing a test script

The tool writes the script's text to a private temporary directory and
runs that copy with `bash`, so what ran is exactly what the result
records. The working directory is a fresh empty directory, removed
afterwards; stdin is empty. The script inherits the caller's
environment plus four variables:

| Variable | Value |
| --- | --- |
| `LLM_PRESERVER_PROMPT` | The `--prompt` text |
| `LLM_PRESERVER_ARCHIVE` | The archive root, absolute |
| `LLM_PRESERVER_PAIRING` | The pairing's directory, absolute |
| `LLM_PRESERVER_PRIMARY` | The primary model file's absolute path |

Use these rather than fixed paths, so one script works on every host,
wherever it mounts the archive. A pairing's companion files (a
projector, a draft model) sit beside the primary or under
`$LLM_PRESERVER_ARCHIVE/models/<owner>/<repo>/`; `pair list` names
them.

The test passes when the script **exits 0 and its stdout meets the
match rule**. Print the answer on stdout, with anything the result
should keep about the run (the engine's path and version, below); send
engine logs to stderr. A server-style engine needs four steps: start,
wait until ready, query, stop. For llama.cpp's `llama-server`:

```bash
#!/usr/bin/env bash
# pair test script: llama.cpp's llama-server, offline.
# LLAMA_SERVER (from the caller's environment) names the binary built
# from the pairing's pinned commit; it defaults to llama-server on PATH.
set -euo pipefail

server="${LLAMA_SERVER:-llama-server}"
port=8080            # the sandbox's own loopback: no host service holds it
url="http://127.0.0.1:${port}"

# Record which binary ran: its resolved path and version, on stdout, so
# the result keeps them. llama-server prints --version on stderr.
echo "engine: $(readlink -f "$(command -v "$server")")"
"$server" --version 2>&1

# Start the server on loopback with the archived file; its logs go to stderr.
"$server" -m "$LLM_PRESERVER_PRIMARY" --host 127.0.0.1 --port "$port" -ngl 99 1>&2 &
server_pid=$!
trap 'kill "$server_pid" 2>/dev/null || true; wait "$server_pid" 2>/dev/null || true' EXIT

# Wait for the model to load: /health answers 503 while loading, 200 when ready.
ready=0
for _ in $(seq 1 900); do
  if curl --silent --fail --noproxy '*' "$url/health" >/dev/null; then
    ready=1
    break
  fi
  if ! kill -0 "$server_pid" 2>/dev/null; then
    echo "llama-server exited while loading" >&2
    exit 1
  fi
  sleep 1
done
if [ "$ready" -ne 1 ]; then
  echo "llama-server was not ready after 900 seconds" >&2
  exit 1
fi

# Build the request with python3, so any prompt text is escaped correctly.
request=$(python3 -c 'import json, os; print(json.dumps({
    "prompt": os.environ["LLM_PRESERVER_PROMPT"],
    "n_predict": 64, "temperature": 0, "stream": False}))')

# Send it and print the generated text on stdout.
curl --silent --fail --noproxy '*' -H 'Content-Type: application/json' \
  -d "$request" "$url/completion" |
  python3 -c 'import json, sys; print(json.load(sys.stdin)["content"])'
```

Run it with the route's service stopped:

```bash
LLAMA_SERVER=/path/to/llama.cpp/build/bin/llama-server \
uv run llm-preserver pair test acme/tiny-chat-GGUF/2026-12-11-llama.cpp \
  --script ./llama-server-test.sh --prompt "The capital of France is" \
  --expect-contains Paris ~/models
```

Notes on the example:

- The endpoints come from the llama.cpp server README
  (https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md,
  retrieved 2026-12-11; llama.cpp is MIT-licensed): `GET /health`
  returns 503 with `"Loading model"` while the model loads and 200
  with `{"status": "ok"}` once it is ready; `POST /completion` takes
  `prompt`, `n_predict`, `temperature`, and `stream`, and returns the
  generated text in `content`. That README describes the current
  `master`; check `llama-server --help` of the build at the pinned
  commit for its flags. The example gives `-ngl` (layers offloaded to
  the GPU) a plain number, which that README accepts alongside `auto`
  and `all`.
- `/completion` sends the prompt as raw text, without the model's chat
  template, so a completion-style prompt ("The capital of France is")
  is the reliable check. `temperature: 0` keeps the answer stable from
  run to run. A route served through `/v1/chat/completions` can be
  tested the same way with that endpoint's request and response
  shape.
- The engine's path and version come first on stdout, so the result
  file records which binary ran. `--version` prints the version and
  build commit and exits; llama.cpp writes it to stderr
  (`llama_print_build_info` in `common/build-info.h` defaults to
  `stderr`, retrieved 2026-12-11), hence the `2>&1`. Keep the match
  rule on the answer, not on these lines.
- `--noproxy '*'` keeps a proxy set in the caller's environment from
  catching the loopback request.
- Set `--timeout` above the script's own readiness wait, so a slow
  load is reported by the script's message rather than as a timeout.
- The `trap` stops the server on every exit; the sandbox ends any
  process left over in any case.

#### Engines that run from a container image

A route whose service starts the engine with `docker run` (or podman)
cannot be tested that way. The sandbox hides the container daemon's
socket ([above](#the-test-sandbox)), because a container the daemon
starts would run outside the sandbox, with the network. Copy the
engine out of the image once and run it directly instead. For a
llama.cpp CUDA server image:

```bash
img=ghcr.io/ggml-org/llama.cpp@sha256:<digest>   # the digest the route runs
dest=~/engines/llama.cpp-<build>
mkdir -p "$dest"
cid=$(docker create --pull=never "$img")
docker cp "$cid:/app" "$dest/app"                          # llama-server and its libggml libraries
docker cp -L "$cid:/usr/local/cuda/lib64" "$dest/cuda-lib64"  # the image's CUDA runtime
docker rm "$cid"
LD_LIBRARY_PATH="$dest/app:$dest/cuda-lib64" "$dest/app/llama-server" --version
```

The paths are the ones `docker image inspect` reported for the
llama.cpp CUDA server image at build 11552 (2026-12-12): entrypoint
`/app/llama-server`, and `LD_LIBRARY_PATH=/usr/local/cuda/lib64`.
Check them in the image you copy from. `-L` follows the image's
`/usr/local/cuda` symlink, so the libraries are copied, not the link.
In the test script, export the same `LD_LIBRARY_PATH` and set
`LLAMA_SERVER="$dest/app/llama-server"`. The GPU driver itself comes
from the host, which the sandbox leaves visible; it must be at least
as new as the image's CUDA runtime needs.

- **Check the version line before trusting a pass.** `--version`
  prints the build number and commit; it should name the pairing's
  engine commit. The tool does not check it ([What a pass
  shows](#what-a-pass-shows)).
- **The copy is outside the archive.** The result records the script,
  which names the copy's path, but not the copy itself. A later
  re-run needs the copy, or the image, again.
- **A smaller run is still a test of the pairing.** The route's
  service may use a long context and many slots; a test can load the
  same files with a short `--ctx-size` on the same GPUs, which needs
  less memory and loads faster.

### Test results

Every run that reaches the script writes one result file into the
pairing's directory:

```text
pairings/<owner>/<repo>/<pairing-id>/tests/<YYYYMMDDTHHMMSSZ>.json
pairings/@<namespace>/<name>/<pairing-id>/tests/<YYYYMMDDTHHMMSSZ>.json
```

The name is the run's UTC start time; a second run started in the
same second gets `-2`, then `-3`. The file is created exclusively and
written whole, never rewritten, and never deleted by the tool; a
failure is kept like a pass. `pairing.json` and `PAIRING.md` are never
touched. The file holds the outcome and its reason, the script's exit
code, the match rule, the prompt, the script text that ran, the last
64 KiB of stdout and stderr (any line the secret scan flags replaced
by `[redacted by llm-preserver: <kind>]`), the sandbox and its
version, the tool version, and the operating system and machine type
(no host name). Fields:
[`data-structures.md`](data-structures.md#pair-test-results-tests).
`verify` does not read `tests/`: results are evidence, not hashed
archive content.

| Outcome | When |
| --- | --- |
| `pass` | The script exited 0 and its stdout met the match rule. |
| `fail` | The script exited non-zero, or exited 0 with no match, or printed more than 16 MiB on stdout (reason `output too large`; stdout is matched in full up to that size). |
| `timeout` | The script was still running at `--timeout`. Its processes are ended and `exit_code` is null. |

stdout and stderr are decoded as UTF-8, with undecodable bytes
replaced. The run prints the outcome, the result path, and the
script's size, SHA-256, timeout, exit code and, for a non-pass, the
reason:

```text
test pass for pairing acme/tiny-chat-GGUF/2026-12-11-llama.cpp; result at <archive>/pairings/acme/tiny-chat-GGUF/2026-12-11-llama.cpp/tests/20261211T093000Z.json
  script: <n> bytes, sha256 <64-hex>
  timeout: 3600 seconds
  exit code: 0
```

A failed or timed-out test exits 5, with the message on stderr. If the
result file cannot be written, the run exits 3 and says why; the
`--json` envelope still carries the result. If the run cannot start
(the temporary directories or the sandbox process fail), it exits 3
with "cannot start the test" and the cause, and writes no result. A
sandbox that started no script exits 3 with "the sandbox did not
start" ([above](#the-test-sandbox)), also with no result.
Ctrl-C ends any test processes, writes no result, and exits 130, also
when it lands during the checks, the probe, or `--plan`, before any
script ran; SIGHUP and SIGTERM do the same and exit 129 and 143.

**The state is derived, never stored.** `status`, `show`, and
`pair list` read each pairing's `tests/` on every run. Any readable
`pass` makes the pairing `proven`, and a later failure does not undo
that; the latest result (newest start time) is still shown, so a
route that stopped working is visible. A result file that cannot be
read, or that needs a newer tool, counts toward nothing and is
reported as unreadable, never as a failure.

**`--plan`** runs every check above, the `bwrap` check, and the
sandbox probe, then stops. It writes nothing and runs no script; its
envelope's `plan` says what would run (the pairing, the script's size
and SHA-256, the match rule, the timeout, the isolation).

#### What a pass shows

A pass shows that the declared script answered offline and met the
match rule. The script's text is kept in the result, so a reader can
check what it loaded and ran, along with whatever it printed about
itself (the example prints the engine's path and version). The tool
does not check either: it records the pairing's engine commit but
cannot tell whether the script loaded the pairing's files or ran a
binary built from that commit. Building the engine at the pinned
commit, and writing a script that uses it and the archived files,
stays with the human or agent running the test.

### `--json` and exit codes (pair)

The envelope is the one [`sources` uses](#--json---plan-and-agents)
(`schema`, `ok`, `exit_code`, `fault_domain`, `message`, `data`,
`next`), with these schemas and `data`:

| Schema | `data` |
| --- | --- |
| `llm-preserver.pair.add/1` | `{id, model_id, path, already_recorded, plan, complete, pairing, pins, partly_paired_sets, advisories}`: `pairing` is the `pairing.json` content (each produced file with its `version` pin; the inlined object omits `min_reader_version`, and `schema_version` 2 implies a minimum reader of 2), `pins` one `sources pin` result per commit (`{url, sha, pinned, unfetchable, complete, plan}`), `partly_paired_sets` the shard sets it [names only in part](#naming-only-some-shards-of-a-set) ([fields](json-output.md#shared-values)), and `advisories` the `advisory:` lines as printed. On a refusal: `{problems: [{code, input, detail}]}`, where `code` is 2 or 5 |
| `llm-preserver.pair.list/1` | `{pairings: [{path, model_id, id, state, closure_incomplete, tests, pairing}]}`: `state` is `proven` or `recorded`; `pairing` is the `pairing.json` content inlined (each produced file with its `version` pin; `min_reader_version` is omitted, and `schema_version` 2 implies a minimum reader of 2); for an unreadable or newer pairing `state` is `unreadable` or `newer`, `pairing` and `tests` are `null`, and `error` says why. `tests` is `{count, latest: {file, started_at, outcome} or null, unreadable: [file names]}`, where `count` counts readable results only. `closure_incomplete` is `null` when `sources.json` cannot be read |
| `llm-preserver.pair.test/1` | `{pairing, plan, outcome, result_path, result}`: `pairing` is the qualified id; `plan` is `{pairing, script_bytes, script_sha256, match: {kind, value}, timeout, isolation: {mechanism, version}}`, filled on every run; `outcome` (`pass`, `fail`, `timeout`), `result_path`, and `result` (the result file's content) are `null` for `--plan`. `result_path` is `null` and `result` still filled when the result could not be written. On a refusal: `{problems: [{code, input, detail}]}`, as for `pair add` |

`pair add`'s fetch events go to stderr as JSON lines, as for `sources
pin`.

| Code | Domain | Cause |
| --- | --- | --- |
| 0 | success | recorded with a complete closure; an identical pairing already recorded; any `--plan` with nothing refused; `pair list`; `pair test` passed |
| 1 | archive/usage | path is not an archive, or a marker the gate refuses; a marker-1 archive (`migrate` in `next`); `sources.json` unreadable or newer; `pairings/` or a directory under `sources/` that is a symlink; a declared source whose bare repo is missing; `pair test` on a `pairing.json` newer than this tool; `pair add` or `pair test` on a produced version whose record or recipe needs a newer reader |
| 2 | user input | any input problem above (a file not archived or with no SHA-256, an unknown produced version or a file not in its record, a wrong role count, an ambiguous or duplicate file, a misspelled id, an undeclared source, a short SHA, an unfetched commit, `--launch` with `--launch-file`, a secret-scan hit); `pair list` given an archive path as its one positional; `pair test` input problems (no such pairing or an unreadable one, a pairing id beginning with `.`, a script that is unreadable, empty, over 1 MiB or not UTF-8, no or two `--expect-*` flags, a pattern that does not compile, an empty match value or one the prompt already meets, a `--timeout` below 1, a prompt over 64 KiB or not UTF-8, a secret-scan hit in the script or prompt); CLI framework usage errors |
| 3 | local environment | git missing or older than 2.32; the pairing directory could not be written (nothing is left behind); a partial closure whose worst fault is a held claim or an unreachable host; `pair test` off Linux, without `bwrap`, with a sandbox that does not start, or with a probe that sees an interface besides `lo` or reaches a masked socket (nothing ran); a `pair test` run that cannot start, or whose sandbox reported no started script (nothing ran, no result written); `pair test`'s result file could not be written (the envelope still carries the result) |
| 4 | hub-side (the git server) | a partial closure for upstream reasons only |
| 5 | integrity | an archived file missing on disk, not a regular file, or of a size its record does not say; a produced version's recipe that no longer hashes to its record's pin; a bare repo changed outside the tool ([repo-config check](#the-repo-config-check)); a partial closure that reached such a repo; for `pair test`, a paired file whose record no longer lists it with the pinned SHA-256, a produced file whose file or version pin no longer matches or whose version is gone, and a test that ran and failed or timed out (the result is written; `data.outcome` tells the two apart) |
| 130 | interrupted | Ctrl-C; under `pair test`, any test processes are ended and no result is written |
| 129 / 143 | terminated | SIGHUP / SIGTERM under `pair test`; the same as Ctrl-C |

When a refusal holds both kinds of problem, 5 wins over 2. Faults of
the archive as a whole (exit 1, git missing, an altered bare repo)
stop the run at once and are not collected with the input problems.
A partial closure exits with its worst code in the order 5, 3, 4, and
the pairing is still written.

## admit — archive a model you made, with its recipe

The archive can also hold models the owner made from archived ones: a
quant, an abliterated or derisked variant, a merge, a fine-tune.
`admit` files such a model as a **produced artifact** under an id of
its own, `@NAMESPACE/NAME`, with the same fixity, locking, and
verification as a pulled model, plus a **recipe** that says how it was
made (ADR 0006, spec 0036). The tool never produces anything: the
owner's quantizer or trainer has already run, and `admit` starts when
the output files exist. It checks what the owner declares, then copies,
hashes, locks, and records the outputs.

```bash
uv run llm-preserver admit @acme/tiny-chat-q4 \
  --output ./out/tiny-chat-Q4_K_M.gguf:gguf/tiny-chat-Q4_K_M.gguf \
  --input acme/tiny-chat/gguf/tiny-chat-F16.gguf \
  --tool https://github.com/ggml-org/llama.cpp@<40-hex-sha> \
  --command-file ./quantize.sh ~/models
uv run llm-preserver show @acme/tiny-chat-q4 ~/models
```

Like `sources` and `pair`, `admit` takes the archive path last
(`LLM_PRESERVER_ARCHIVE` works), never prompts, and supports `--json`
and `--plan` (ADR 0005).

### Flags

`admit @NAMESPACE/NAME --output LOCAL:ARCHIVED ... --input PATH ...
--tool URL@SHA (--command TEXT | --command-file FILE) [--config FILE ...]
[--aux FILE ...] [--store-aux FILE ...]
[--reproducible deterministic|nondeterministic|unknown]
[--note TEXT] [--plan] [--json] [ARCHIVE]`

| Flag | Meaning |
| --- | --- |
| `@NAMESPACE/NAME` | The produced id. Each part is a letter or digit followed by letters, digits, `.`, `_`, or `-` (the hub id rule). The leading `@` keeps it apart from every hub id. A NAME that is a reserved Windows device name (`con`, `prn`, `aux`, `nul`, `com1`-`com9`, `lpt1`-`lpt9`, with any extension) is refused at exit 2 (0.5.1). |
| `--output LOCAL:ARCHIVED` | A file the owner's tool wrote, and its path inside the version. Repeatable; at least one. Split at the last `:`. `ARCHIVED` is `<format>/<file>` at least, the format one of `gguf`, `hf-snapshot`, `mlx`. A segment that is a reserved Windows device name is refused at exit 2 (0.5.1), as for `--store-aux`. |
| `--input PATH` | An archived file the outputs were made from. Repeatable; at least one. `OWNER/REPO/PATH` names a hub model's file, as `pair add --file` does; `@NAMESPACE/NAME/v<N>/PATH` names a file of an admitted version. |
| `--tool URL@SHA` | The tool that made the outputs: a declared source URL ([URL rules](#url-rules)) and a full 40-hex commit. Exactly one; required. Split at the last `@`. |
| `--command TEXT` | The command that made the outputs, stored verbatim and never parsed. UTF-8, at most 1 MiB. The recipe stores it JSON-escaped (non-ASCII and control characters take up to six bytes each), and a recipe above 8 MiB once written is refused at exit 2, naming `--command / --note`, because no reader would read it. |
| `--command-file FILE` | Read the command from a file instead: its bytes verbatim, minus one trailing newline. Use it for anything with quotes or `$VARS`. Exactly one of `--command` and `--command-file` is required. |
| `--config FILE` | A file the command read (a merge config, a quantization recipe, a training config). Repeatable. Copied into the version's `recipe/configs/` under its base name. UTF-8 text, at most 1 MiB; two with the same base name are refused, and so is a reserved Windows device name (as for `--store-aux`). |
| `--aux FILE` | An auxiliary input: an imatrix, a calibration set, training data. Repeatable. Hashed and recorded by base name, SHA-256, and size, marked `stored: false`; **no copy is kept**. Two with the same base name (compared ignoring case, across `--aux` and `--store-aux`) are refused, as for `--config`. |
| `--store-aux FILE` | An auxiliary input to keep with the version. Repeatable. Checked and recorded as `--aux` is, marked `stored: true`, and copied into the version's `recipe/auxiliary/` under its base name, hashed from the staged copy and locked read-only like an output (spec 0038). A base name that is empty, holds control characters, or is a reserved Windows device name (`con`, `prn`, `aux`, `nul`, `com1`-`com9`, `lpt1`-`lpt9`, with any extension) is refused at exit 2: an archive on an SMB share lists such a name under a mangled short name, and `verify` would report it as drift. Storing is chosen per input: a re-admission that stores an input an earlier version did not is a different recipe and writes a new version. |
| `--reproducible` | `deterministic`, `nondeterministic`, or `unknown` (the default). The owner's claim; recorded, never checked. |
| `--note TEXT` | Free text stored verbatim in the recipe. |
| `--plan` | Run every check and report the version that would be written; copy, hash outputs, pin, and write nothing. |
| `--json` | Write one envelope to stdout ([below](#--json-and-exit-codes-admit)). |

### Checks, all at once

Every input is checked before anything is copied. A refusal lists
every problem in one run, each naming its flag, and writes nothing
(the `pair add` contract):

- **The id** must follow the rule above. An id that differs from an
  archived `@` id, or an archived `@` namespace, only by case is
  refused on every filesystem, naming the archived spelling, because
  archives are copied to case-insensitive shares.
- **Each `--input`** must be in its record **with a SHA-256** (else
  exit 2) and on disk as a regular file of the recorded size (else
  exit 5). Size, not a re-hash, is checked, as for `pair add`; `verify`
  hashes. The same input twice is refused. An input from a produced
  version needs that id spelled exactly and that version to exist; the
  version's `recipe/recipe.json` is re-hashed against the SHA-256 its
  record holds, and a mismatch is exit 5. A version whose record or
  recipe needs a newer reader stops the run at exit 1 ("upgrade
  llm-preserver"), as the `pair` commands do for a newer file.
- **`--tool`** must be a declared source holding the commit, checked
  exactly as `pair add` checks `--engine` and `--commit`: a full 40-hex
  SHA, not an abbreviation, branch, or tag. Refusals put `sources add`
  or `sources sync --url` in `next`.
- **Each `--output`** must be a regular file (a symlink is refused),
  and its `ARCHIVED` path a relative path with no `..` or control
  characters, under a known format directory, not a tool-owned name,
  and not named by another `--output`. Two `ARCHIVED` paths that differ
  only by case in any component (`gguf/Sub/x` and `gguf/sub/y`) are
  refused, since archives are copied to case-insensitive shares; so is
  a path that is a directory of another (`gguf/x` and `gguf/x/y.gguf`),
  which would have to be a file and a directory at once.
- **The command, the note, and every config** pass the
  [secret scan](#the-secret-scan) `pair add` uses. A hit refuses at
  exit 2, naming the input and line, never the value. There is no
  override, and an admitted version can never be edited.
- **Each input model's license files** are read from the archive and
  hashed against their record, or against the recipe of a produced
  input ([below](#license-files)). A missing or changed one is exit 5.

`--aux` and `--store-aux` files are hashed only once every other check
has passed, since they can be large. A `--store-aux` file is read twice:
hashed here, then hashed again from its staged copy.

**Every reader reads what `admit` writes.** A config is read back by
`show`, `verify`, and `remove` up to 1 MiB, the same limit `admit`
accepts; a `recipe.json` up to 8 MiB, and `admit` refuses a recipe
larger than that. An admitted version therefore never makes a later
`remove` stop at exit 1 on a recipe it cannot read.

### What the recipe pins

Each version's `recipe/recipe.json` records:

- every input, pinned by the SHA-256 its record holds; an input from a
  produced version also pins that version by its recipe SHA-256;
- the tool's source URL and commit;
- the command, the configs (base name and SHA-256), the auxiliary
  inputs (base name, SHA-256, size, and `stored`: `true` for a
  `--store-aux` input kept at `recipe/auxiliary/<name>`, `false` for an
  `--aux` one), `reproducible`, and the note;
- the license of every input model, as its record states it, carried
  and never judged. For an input from a produced version, that
  version's recipe licenses are carried forward, each marked as coming
  through (`via`) that version;
- `license_files`: each license file copied into the version, with
  the model it came from, its path in that model's record, where the
  copy is stored, its SHA-256 and size, and `via` when it was carried
  through a produced input ([below](#license-files)).

The recipe holds no date, version number, id, output list, or local
path, so the same recipe always has the same SHA-256. That SHA-256,
with the version number, is the version's identity. Its format is in
[`data-structures.md`](data-structures.md#produced-artifacts).
Versions written by this tool use recipe schema 2 (spec 0038); a
schema-1 version written by 0.4.0 is never rewritten and stays
readable ([upgrade first](#upgrade-every-host-before-the-first-admit-with-050)).

### License files

Every version carries copies of its input models' license files, so
the terms travel with the derivative: a version directory copied
elsewhere holds them, and they stay if an input's own license file is
later removed (ADR 0006 rule 6, spec 0038). The files are copied, never read
or matched against a use.

- **From a hub input:** every current file in the model's record whose
  base-name stem (the name before its first dot, any case) is
  `license`, `licence`, `notice`, `copying`, or `use_policy`, or
  starts with one of them followed by `-` or `_` (`LICENSE-MODEL`,
  `LICENSE_GEMMA`, `NOTICE-THIRD-PARTY.md`), from every artifact of
  the model, not only the one holding the input
  file. Superseded copies (left by `pull --replace`) are skipped. Each
  is read from the archive, hashed, checked against the SHA-256 its
  record holds, and copied to
  `recipe/licenses/<owner>--<repo>/<record path>`.
- **From a produced input:** every entry of that version's
  `license_files` is copied from that version to the same path, with
  `via` naming the version (`@NAMESPACE/NAME/v<N>`), so license files
  carry through a chain. Each is checked against the SHA-256 that
  version's recipe pins.
- **The same path from two inputs:** with the same SHA-256 it is
  copied once (each route keeps its own `license_files` entry). With a
  different SHA-256 the later one goes to
  `recipe/licenses/<owner>--<repo>/<first 12 hex of its SHA-256>/<record path>`,
  so no terms are dropped. The order is fixed: direct before carried,
  then by model id, path, and SHA-256.
- **A listed file missing on disk, or not matching its SHA-256,**
  refuses the admission at exit 5, naming the file, with
  `verify --repo OWNER/REPO` (or `verify --repo @NAMESPACE/NAME` for a
  carried one) in `next`. Nothing is copied. `--plan` refuses the same
  way.
- **A license file whose record entry has no SHA-256** is copied all
  the same; the staged copy's hash is recorded, and a `note:` on
  stderr says it could not be checked against its record.
- **An input with no license file** (a hub record listing none, or a
  schema-1 produced input) is not an error: a `note:` on stderr names
  it (`note: input <id> has no license file to copy; ...`), and
  `licenses` still carries the license string its record states.
- Each copy is hashed again from its staged copy and locked read-only.
  A copy that hashes differently from its check (the file changed
  during the run) refuses at exit 5, "changed during admit", and
  nothing is published.
- `manifest-sha256.txt` lists record files only; the recipe pins the
  copies, and `verify` checks them against it.

**The tool commit is pinned.** After the checks pass, the tool commit
and its submodule closure are pinned exactly as
[`sources pin`](#sources-pin) does (this can fetch submodule repos over
the network), so a later `sources sync` or gc never loses a recipe's
commit. A closure that cannot be followed completely still admits the
version, then exits with `sources pin`'s partial code (5, then 3, then
4) with `sources pin` in `next`, as `pair add` does.

### Versions and layout

Each admission is a new version, `N` one more than the highest
existing one (1 for the first):

```text
models/
  @acme/                            # @NAMESPACE
    tiny-chat-q4/                   # NAME
      v1/
        model-record.json           # schema 8: provenance "produced", version and recipe SHA-256
        MODEL-RECORD.md             # generated from the JSON; never read back
        manifest-sha256.txt         # sha256sum -c lines for the outputs and the record
        recipe/
          recipe.json               # the recipe, canonical bytes
          configs/                  # each --config, under its base name (empty when none)
          auxiliary/                # each --store-aux, under its base name, locked a-w (absent when none)
            imatrix.dat
          licenses/                 # the input models' license files, locked a-w (absent when none)
            acme--tiny-chat/        # <owner>--<repo> of the model the file came from
              gguf/docs/acme--tiny-chat/
                LICENSE             # at its path in that model's record
              <sha12>/gguf/docs/acme--tiny-chat/
                LICENSE             # only when two inputs carry different bytes at one path
        gguf/
          tiny-chat-Q4_K_M.gguf     # the output, locked a-w
      v2/
```

- The record is a model record every reader understands: one artifact
  per format directory used, every artifact and file with provenance
  `produced`, `hub_id` the produced id, and a `produced` block naming
  the version and the recipe SHA-256. Its `license` is null: the input
  licenses live in the recipe, and `status` does not flag a version
  for a missing license.
- Outputs are **copied**, never moved or hard-linked (the archive is
  often another filesystem). Each is hashed from the copy in the
  archive's staging area, not from `LOCAL`, then locked read-only like
  pulled payload. `LOCAL` is left untouched.
- A version is assembled in `.staging/@NAMESPACE/NAME/admit-<pid>/`
  and appears as `v<N>/` by one rename, complete or not at all. A
  second `admit` of the same id while one runs is refused at exit 3.
  A failed run removes its staging directory.
- **A version never changes.** There is no edit. A different recipe or
  different output bytes make a new version beside the old one; a
  mistaken version is removed whole with
  [`remove --version`](#removing-a-produced-version).

**Identical re-admission is a no-op.** When an existing version has the
same recipe content and the same output paths and hashes, `admit`
reports that version (`already_admitted: true`), copies and writes
nothing, and exits 0. An agent retrying after a dropped connection does
not duplicate a large version.

- "The same recipe content" compares the inputs and their pins, the
  tool and its pin, the command, configs, auxiliary inputs (whether
  each is stored included), `reproducible`, and the note. It ignores
  every reference's schema stamp (the input records' and the tool
  commit's `sources.json` format), the recipe's own `schema_version`
  and `min_reader_version`, the input license text, and the copied
  license files. Those change when an input record is re-saved (a
  later `pull` stamps the current schema, a license is respelled), a
  later tool writes a newer `sources.json` or `recipe.json` format, or
  a license file is copied, so neither a record upgrade nor a tool
  upgrade duplicates a version. The stored recipe keeps them, and its
  SHA-256 is still the hash of its bytes, so two matching versions can
  show different recipe SHA-256s.
- So a version written by 0.4.0 (recipe schema 1, no license copies)
  re-admitted identically with this tool is still `already admitted`,
  and stays without license copies: a version never changes. To get a
  version that carries them, admit a different recipe (a changed note
  is enough), which writes a new version beside it.
- Storing an auxiliary input is part of the recipe: a re-admission
  with `--store-aux` for an input the earlier version recorded with
  `--aux` writes a new version. A stored copy cannot be added to an
  existing version.
- Only when a version with the same recipe content records exactly
  these output paths at these sizes are the local outputs hashed, in
  place and read-only, and compared with its record. Nothing is copied
  for the comparison.
- The identical check confirms the archived copy by existence and size
  only; it does not re-hash the archived outputs, which would cost as
  much as the admission, and it does not look at the version's stored
  aux or license copies. So an already-admitted result puts
  `verify --repo @NAMESPACE/NAME` in `next`; `verify` re-hashes them.
- A matching version is the answer only while its own outputs are on
  disk at their recorded sizes. One whose outputs are missing or
  resized is not "already admitted": a new version is written beside
  it, the message and `data.damaged_matches` name the damaged one, and
  `verify --repo @NAMESPACE/NAME` is in `next`. The damaged version is
  never rewritten.
- The tool pin is still re-walked, so a re-run completes an incomplete
  closure.

**Leftover staging.** A run killed outright (`kill -9`, power loss) can
leave `.staging/@NAMESPACE/NAME/admit-<pid>/`. It is never deleted
automatically. The next `admit` of that id names it on stderr (and in
`data.leftover_staging`) without changing its exit code; inspect it,
then remove it by hand. A staging directory whose run still holds the
id's claim (a live pid on this host, or any run on another host) is not
left over and is not named, so a `--plan` beside a running `admit`
never calls its directory killed. `verify --staging` lists it as
`@NAMESPACE/NAME`; `--staging --repo` takes hub ids only.

**`--plan`** runs every check, hashes the `--aux` and `--store-aux`
files and the input models' license files (the recipe SHA-256 needs
them), and reports the id, the version `N` it would write, the recipe
SHA-256, each output with its size, each aux input it would store
(`would store aux <name> as recipe/auxiliary/<name>  <size> bytes`), and
each license file it would copy
(`would copy license <owner>/<repo>/<path> as <stored_as>`, with
`via @NAMESPACE/NAME/v<N>` for a carried one). A real run prints the
same lines as `stored aux` and `copied license`. `--plan` hashes no
output, copies nothing, raises no marker, and fetches nothing. When an
existing version has the same recipe content (as above) it names it
(`matches_recipe_of`); the real run then compares output hashes and
reports that version if they match too.

**Progress.** Each output is read twice when it is admitted: copied
into staging, then hashed from the copy. Each step is one event on
stderr per output, `output-copy` (`{path, size}`) and `output-hash`
(`{path}`): a `copying ...` / `hashing ...` line, or under `--json` a
JSON line as `sources pin` writes its fetch events. Each stored aux
input and each license copy fires the same two events, with its path
inside the version (`recipe/auxiliary/<name>`, `recipe/licenses/...`). An
identical re-admission's in-place hash is an `output-hash` event too,
with the local path as `local`.

**Notes.** `note:` lines go to stderr in both modes and never change
the exit code: a leftover staging directory, an input model with no
license file to copy, and a license file whose record holds no
SHA-256.

### The archive marker raises to 4

The first `admit` raises the archive marker to
`{"schema_version": 4, "min_reader_version": 4}`, just before the
first version appears. A tool released before spec 0036 (`v0.2.x` and
earlier) does not know `@` directories: it would report them as drift
and crash `migrate --to`. Marker 4 makes it stop with "upgrade
llm-preserver" instead, for reads as well as writes. **Every host that
uses the archive upgrades** before, or right after, the first `admit`.
`--plan` raises nothing, and an archive with no produced versions keeps
its marker-3 bytes. A marker-1 archive is refused at exit 1 with
`migrate` in `next`.

Records this tool writes are record schema 8, including hub records it
re-saves (a `pull` into an existing model, a pattern `remove`), so a
host that has not upgraded shows `newer record schema` for those too.

### Upgrade every host before the first admit with 0.5.0

From 0.5.0 (spec 0038), every `admit` writes recipe schema 2 with
`min_reader_version` 2, whether or not it stores anything, since
almost every input has a license file to copy. The archive marker
stays 4. A 0.4.0 host reads a schema-2 version as needing a newer
reader:

- its `verify` and `show` report the version as newer;
- its `admit` and `pair add` stop at exit 1 ("upgrade llm-preserver")
  on an input or a paired file from that version;
- its `admit` into an id that already holds a schema-2 version does
  **not** fail closed: it skips that version as newer when looking for
  an identical one, so a repeat of the same admission writes a
  duplicate `v<N+1>` and exits 0;
- its `remove` fails closed (exit 1) while a schema-2 recipe is in the
  archive, since it cannot prove a file unreferenced (removing that
  version itself is the one exception).

**Upgrade every host that shares the archive to 0.5.0 before the first
`admit` with it.** Versions 0.4.0 wrote keep schema 1 and stay
readable.

**0.5.0 stored aux copies under `recipe/aux/`; 0.5.1 uses
`recipe/auxiliary/`.** `aux` is a reserved Windows device name, and an
archive on an SMB share lists it under a mangled short name, so on such
a share 0.5.0's own `verify` reported the stored copy's directory as
unrecorded. Under 0.5.1 a version that 0.5.0 admitted with
`--store-aux` reports its stored copy as missing and the old directory
as unrecorded (exit 5), on any filesystem. The reverse also holds: a
0.5.0 host reports a version 0.5.1 admitted with `--store-aux` as
drift, and its own `admit --store-aux` still writes `recipe/aux/`, so
upgrade every host that shares an archive to 0.5.1 before the next
`admit --store-aux`. To fix an affected version, copy its outputs and
stored copies out first if you no longer have them, remove it with
`remove @NAMESPACE/NAME --version N` (allowed while no pairing uses it
and no other version's recipe takes an input from it), and admit it
again with 0.5.1. Versions admitted without `--store-aux` are
unaffected.

### Example: a GGUF quant made with `llama-quantize`

The `llama-quantize` usage below is from llama.cpp's
[`tools/quantize/README.md`](https://raw.githubusercontent.com/ggml-org/llama.cpp/master/tools/quantize/README.md),
retrieved 2026-12-12 (llama.cpp, MIT License): the input GGUF, the
output GGUF, then the quant type (`Q4_K_M`, `Q5_K_M`, `Q3_K_M`, ...),
with an optional thread count after it, and
`--imatrix file_name` to "use data in file_name as importance matrix
for quant optimizations".

The owner archived `acme/tiny-chat` with its F16 GGUF, declared and
synced llama.cpp with `sources add`, built `llama-quantize` from a
commit in the archived copy, and ran it with an importance matrix:

```bash
# quantize.sh, the command as run (stored verbatim in the recipe)
llama-quantize --imatrix imatrix.dat tiny-chat-F16.gguf tiny-chat-Q4_K_M.gguf Q4_K_M
```

Then, check first, and admit:

```bash
uv run llm-preserver admit @acme/tiny-chat-q4 \
  --output ./tiny-chat-Q4_K_M.gguf:gguf/tiny-chat-Q4_K_M.gguf \
  --input acme/tiny-chat/gguf/tiny-chat-F16.gguf \
  --tool https://github.com/ggml-org/llama.cpp@<40-hex-sha> \
  --command-file ./quantize.sh \
  --store-aux ./imatrix.dat \
  --reproducible unknown \
  --note "built at the tool commit with CUDA; 1x 24GB GPU" \
  --plan ~/models
# then the same command without --plan
```

The version lands at `models/@acme/tiny-chat-q4/v1/`, with the
imatrix stored at `recipe/auxiliary/imatrix.dat` and `acme/tiny-chat`'s
license files under `recipe/licenses/acme--tiny-chat/`. With `--aux`
instead of `--store-aux` the imatrix is recorded by SHA-256 and size
only, so keep it elsewhere if a re-run must reproduce the quant. A later `Q5_K_M` from the same input is
a different recipe (the command differs): either a new version of the
same id or an id of its own, such as `@acme/tiny-chat-q5`.

### `--json` and exit codes (admit)

The envelope is the one [`sources` uses](#--json---plan-and-agents),
with schema `llm-preserver.admit/1`. `data` is
`{id, version, path, recipe_sha256, plan, written, already_admitted,
matches_recipe_of, damaged_matches, complete, outputs, pins,
leftover_staging, stored_aux, license_files,
models_without_license_files}`:

- `version` is `N`; `path` the version directory (where it would go,
  for a plan).
- `written` is true only when a new version was written.
- `matches_recipe_of` is, for a plan, the `N` of an existing version
  with the same recipe content, else `null`.
- `damaged_matches` lists the `N` of each version that holds this
  recipe and these outputs by its record but whose outputs are missing
  or resized; a new version was written beside them.
- `complete` is false when the tool pin's submodule closure is
  incomplete.
- `outputs` is `[{path, size, sha256}]`, `sha256` `null` for a plan.
- `pins` is the `sources pin` result for the tool commit (`{url, sha,
  pinned, unfetchable, complete, plan}`).
- `leftover_staging` lists staging directories a killed run left.
- `stored_aux` is `[{name, path, size, sha256}]`, one per aux input
  this run stored at `path` (`recipe/auxiliary/<name>`), or would store for
  a plan; empty when already admitted.
- `license_files` is the recipe's `license_files` entries this run
  copied, or would copy for a plan (`[{model_id, source_path,
  stored_as, sha256, size, via}]`); empty when already admitted.
- `models_without_license_files` names each input model with no
  license file to copy (a hub id, or `@NAMESPACE/NAME/v<N>` for a
  produced input); each also gets a `note:` on stderr.

The schema id stays `llm-preserver.admit/1`: these keys were added,
none changed.

On a refusal `data` is `{problems: [{code, input, detail}]}`, `code`
2 or 5. Fetch events from the tool pin and the per-output
`output-copy` / `output-hash` events go to stderr as JSON lines, as for
`sources pin`.

| Code | Domain | Cause |
| --- | --- | --- |
| 0 | success | admitted with a complete closure; an identical version already admitted (nothing written; `verify --repo` in `next`); any `--plan` with nothing refused |
| 1 | archive/usage | path is not an archive, or a marker the write gate refuses; a marker-1 archive (`migrate` in `next`); `sources.json` unreadable or newer; an input version whose record or recipe needs a newer tool ("upgrade llm-preserver"; the run stops there, before the other checks are listed); a symlinked or non-directory path on the way to the version; a marker that could not be raised |
| 2 | user input | any input problem above (a malformed or case-variant id, a bad `--output`, an input not in its record or recorded without a SHA-256, an unknown produced id or version, a duplicate input, an undeclared source, a short SHA, an unfetched commit, no or two of `--command` / `--command-file`, an oversized or non-UTF-8 command or config, a recipe above 8 MiB once written, duplicate config, `--aux`, or `--store-aux` names (compared ignoring case, across both aux flags), a `--store-aux` base name that is empty or holds control characters, colliding `--output` paths (case variants, a path below another), an invalid `--reproducible`, a secret-scan hit); CLI framework usage errors |
| 3 | local environment | git missing or older than 2.32; another `admit` of the same id is running; a copy, hash, or write failed (an output, a stored aux input, or a license copy), a full disk and a failed publishing rename included; the message names the file when the OS does, as `cannot read <file>` when a `--store-aux` file or archived license file vanished after the checks (nothing is left in staging, and an empty `models/@NAMESPACE/NAME/` or `models/@NAMESPACE/` this run created is removed); a version directory that appeared from outside the run after the checks (never written over); a partial closure whose worst fault is a held claim or an unreachable host (the version is admitted) |
| 4 | hub-side (the git server) | a partial closure for upstream reasons only (the version is admitted) |
| 5 | integrity | an archived input missing on disk, not a regular file, or of a size its record does not say; an input version whose `recipe/recipe.json` no longer matches its record; an input model's license file listed in its record (or in a produced input's recipe) but missing on disk, or not matching its SHA-256 (nothing copied; `verify --repo` in `next`); an `--aux` or `--store-aux` file or archived license file whose size changed while it was hashed, "changed during admit" (nothing admitted); a `--store-aux` file or license file whose staged copy hashes differently from its check, "changed during admit" (nothing published); a partial closure that reached an altered bare repo (the version is admitted) |
| 130 | interrupted | Ctrl-C; the staging directory is removed and nothing is admitted, unless the interrupt landed after the version's rename: then the message names the admitted version and `verify --repo` |
| 129 / 143 | terminated | SIGHUP / SIGTERM; the same as Ctrl-C |

When a refusal holds both kinds of problem, 5 wins over 2.

## status — inventory table

```bash
uv run llm-preserver status ~/models
```

One row per archived model: roles (role-less models group under
"(no role)"), formats, human-readable size (binary units, the same
rendering as pull's confirmations and remove's previews), completeness,
and pairing. The fast answer to "what is on the shelf." Exact byte
counts live in `show`. When the archive has `sources/`, an engine
sources section follows the table ([below](#pairing-marks-and-engine-sources)).

Produced versions ([`admit`](#admit--archive-a-model-you-made-with-its-recipe))
follow the hub models in the same table, one row per version, labelled
`@NAMESPACE/NAME v<N>`. The size is the version's recorded outputs,
and the completeness cell is read from the version's record like any
other (a version is never flagged `no license`: its input licenses
live in the recipe). The pairing cell takes the same marks as a hub
row ([below](#pairing-marks-and-engine-sources)), per version: it
counts only the pairings that use a file of that version (spec 0037).

Narrow the view with `--models` (the model table only) or `--engines`
(the engine section only); both flags, like neither, show everything.
`--models` also skips the engine section's size walk over every
source repo, which is the slow part of `status` on a network mount.
`--engines` on an archive without `sources/` prints `no engine
sources` and exits 0.

```bash
uv run llm-preserver status --models ~/models
uv run llm-preserver status --engines ~/models
```

`--json` writes the same facts as one JSON object
([`json-output.md`](json-output.md#status-llm-preserverstatus1)), in any of
these forms.

### Lineage grouping

Rows are grouped by declared lineage (ADR 0003). A model whose record
names a `base_model` is indented one level under that base:

```
model                         formats      roles      size      completeness
zai-org/GLM-4.7-Flash         hf-snapshot  (no role)  58.2 GiB  ok
  unsloth/GLM-4.7-Flash-GGUF  gguf         (no role)  16.4 GiB  ok
```

The old layout said this with the directory tree; one directory per
source repo says it here instead. The claim comes from the record and
nothing else — `status` walks `models/*/*` to see which directories
exist, but makes no network call — so it is
only as good as its `base_model_source` (`show` names that origin: the
model card, your `--base-model`, or a migration's reading of the old
directory nesting).

**A base the archive does not hold still gets a row**, parenthesized,
with a dash in the formats, roles, and size cells:

```
model                            formats  roles      size      completeness
(Qwen/Qwen3-Coder-Next)          -        -          -         not archived
  unsloth/Qwen3-Coder-Next-GGUF  gguf     (no role)  46.6 GiB  ok
```

`not archived` is not a completeness verdict — there is no record to
assess. The row reports one fact: something on the shelf declares this
id as its base, and the archive has no directory for it. Such a row
never appears alone, since it exists only because a derivative
references it.

The tool states the fact and never recommends. Whether a given gap is
worth closing — and the one case where a missing base is a hard
runtime dependency rather than provenance — is covered in
[`what-to-archive.md`](what-to-archive.md).

**Indentation is one level, never deeper.** Only a base that declares
no base of its own adopts, so in a chain of three the middle model
indents under the first and the third returns to the left margin.
Longer chains exist across records — each record stores one hop, and
those hops connect — but the renderer stops at one level rather than
nesting them.

A row at the left margin therefore does not prove that model derives
from nothing. It means the model declares no base at all, or that the
base it declares is itself a derivative. A declared base the archive
does not hold does *not* produce a margin row — it produces the
`not archived` header above, with the derivative indented under it.
`show` is the way to read a single model's declared base without the
grouping in the way.

### The completeness column

The column reports the health of the model's *record*. Its flags and
`size` come from the record alone. Several problems join with commas.

| Cell | Meaning |
| --- | --- |
| `ok` | None of the below apply |
| `no record` | The model directory has no `model-record.json` |
| `record unreadable` | The record is present but failed to load or validate. The roles cell shows `-` rather than "(no role)" — roles are unknown, not absent |
| `newer record schema` | The record's `record_schema_version` is newer than this tool understands. Flagged, never refused, so read-only inspection of a future archive still works |
| `no license` | The record carries no license label |
| `missing checksums` | At least one file entry has no SHA256, so `verify` cannot prove that file valid |

**`ok` means the model describes itself completely — not that its files
are present or intact.** That distinction is deliberate: `status` is a
metadata report that checks no file. Auditing disk against the record is
[`verify`](#verify--audit-the-archive-against-its-records), which has
its own separate vocabulary (*complete* = every expected file present,
*valid* = every hash matches). A model can read `ok` here and still be
missing every byte on disk.

#### Incomplete shard sets

A weight split into shards needs all of them to load. When the record names
only some, the cell says so after its flags (spec 0041):

| Cell | Meaning |
| --- | --- |
| `ok · 8/9` | One sharded set: the record names 8 of the 9 shards it needs |
| `ok · 8/9 filename-derived` | The same, but the 9 comes from the file names, not from metadata |
| `ok · 2/5 (paired)` | A pairing names at least one of the archived shards and none of the missing ones |
| `ok · 2 partial shard sets` | Several partial sets; ` (1 paired)` follows when a pairing names one of them |
| `ok · 1 uncounted shard set` | Names shaped like shards that the tool cannot count. `--json` calls this state `unrecognized` |
| `ok · 3 complete, 2 uncounted shard sets` | The same beside other sets: every set is counted by state, complete ones included. Partial ones read `1 partial`, with ` (1 paired)` at the end as above |

Nothing is added when every set is complete. This is an advisory: the gap may
be deliberate, and it never changes `verify`'s verdict. `show` names the
missing shards.

Uncounted does not mean damaged: the tool cannot tell whether the set is
complete. `show` and `verify` say why it has no count: the files are in a format the tool does not read as shards, or the
total is not believable.

```text
- gguf/extra/tiny-chat-Q4_K-*.gguf_file: not counted: .gguf_file is not a shard format this tool reads
- gguf/huge-*.safetensors: not counted: a total of over 65536 is not believable
```

When the gap is deliberate, record the setup that uses the shards with
[`pair add --note`](#naming-only-some-shards-of-a-set). There is no separate
command for it. `show` and `verify` then end a partial set's line with that
pairing, and `show` adds its note (spec 0043):

```text
Shard sets:
- gguf/XS/tables-*.gguf: 2/5 shards (split.count), missing 1-3; named by pairing acme/big-GGUF/2026-12-18-engine-4 and 3 more
  note: The engine reads only shards 4 and 5, the lookup tables.
```

- A pairing counts when it names at least one archived shard of the set and
  none of the missing ones. It may be filed under any model.
- With several, the newest one that has a note is printed, or the newest one
  when none has. The others are only counted; `pair list` shows them all.
- The tool does not judge whether the note explains the gap. It matches file
  paths, not hashes: whether the pinned bytes are still there is in
  `verify`'s [pairings section](#pairings).
- When no pairing names the set, the line points here instead: `no pairing
  names it (if the gap is meant, 'pair add --note' can record why)`. That is
  left out when it might be wrong: some pairing in the archive could not be
  read, or a pairing names one of the missing shards or the set's own
  `.safetensors.index.json`. Naming only the index does not count as using
  the set: an index asks for every shard.

The count comes from what is already archived, never from the hub: the
safetensors index, or `split.count` in one GGUF shard's header. `status`
therefore opens one small piece of payload metadata per set, which is most of
its time on a network mount. When that metadata is missing or unusable, the
`-of-NNNNN` in the names is used instead.

### Pairing marks and engine sources

The `pairing` column answers "which of my models could I not run"
(spec 0033). It is derived by reading `pairings/` on every run; nothing
about it is stored in the record.

| Cell | Meaning |
| --- | --- |
| `unpaired` | No pairing references any file of this model, as primary or as a companion |
| `<pairing id> proven` | The newest pairing referencing the model is filed under the model itself, and at least one readable [`pair test`](#pair-test) result of it passed |
| `<pairing id> recorded` | The same, with no passing test result yet |
| `<owner>/<repo>/<pairing id> proven` (or `recorded`) | The newest pairing referencing the model is filed under another model, which uses this one as a companion (a projector, a draft model). A pairing filed under a produced id reads `@<namespace>/<name>/<pairing id>` |
| `..., last test failed <date>` | That pairing's latest test result (newest start time) is a `fail` or a `timeout`; `<date>` is its UTC start date. A pairing can be `proven` and still show this: a later failure does not undo an earlier pass |
| `..., closure incomplete` | That pairing's engine or dependency pin lacks its full submodule closure |
| `..., <older id> proven` | The newest pairing is not `proven`, but an older pairing referencing the model is; the newest such one is named, in the same bare or `<owner>/<repo>/<id>` form. A correction recorded as a new pairing does not hide the model's proven route |
| `unknown` | A pairing filed under this model cannot be read, or `pairings/` itself cannot be read |
| `newer pairing` | A pairing filed under this model needs a newer tool to read: its `min_reader_version` (or, without one, its `schema_version`) is newer than this tool |
| `-` | A base the archive does not hold (nothing to pair) |

A produced version's row (`@NAMESPACE/NAME v<N>`) uses the same cells,
scoped to that version: it counts the pairings that use any file of
`v<N>`, wherever they are filed. The id is bare for a pairing filed
under the produced id and qualified (`<owner>/<repo>/<pairing id>`)
for one filed under a hub model that pairs the version as a companion.
A pairing filed under the produced id that cannot be read makes every
version row of that id `unknown` (or `newer pairing`): it may use any
version. A row counts only the pairings that use a file of that
version, so a version no pairing uses stays `unpaired`.

The suffixes appear in that order:
`2026-12-11-llama.cpp proven, last test failed 2026-12-12, closure incomplete`,
or, for a newer pairing not yet proven next to an older one that is,
`2026-12-14-llama.cpp recorded, last test failed 2026-12-14, 2026-12-11-llama.cpp proven`.

`unknown` and `newer pairing` win over a `proven` or `recorded` mark: the pairing
the tool cannot read may be the newest, and it cannot tell. When any
pairing cannot be read, the table is printed anyway, followed by
`note: N pairing(s) could not be read ...; pairing marks may be
incomplete`, because an unreadable pairing filed under one model may
also reference others as companions.

When the archive has `sources/`, the engine sources section answers
the other direction, "which engines am I keeping that nothing needs".
One line per declared source: URL, size on disk (`missing` when the
bare repo is gone or cannot be read, rather than a misleading `0 B`),
last sync date (or `never synced`), pin count, and how many pairings
use it as engine or dependency, or `unpaired` when none do (`pairings
unknown` when `pairings/` cannot be read):

```text
engine sources:
  https://github.com/ggml-org/llama.cpp  1.2 GiB  synced 2026-12-10  2 pins  1 pairing
  https://github.com/acme/helper         3.4 MiB  synced 2026-12-10  1 pin   unpaired
  https://github.com/acme/kernels        9.1 MiB  sync failed 2026-12-11  1 pin   1 pairing
```

An archive without `sources/` prints no section. A `sources/` or
`sources.json` that cannot be read becomes one `error: cannot list
engine sources: ...` line in the section; the model table still
prints and the exit code is unchanged. A source whose last recorded
sync failure is newer than its last success reads `sync failed <date>`
in place of `synced <date>` (spec 0034); run `sources sync --url` to
see the error, or `show <url>`.

## show — one model's record, one produced id, or one source's pins

```bash
uv run llm-preserver show Qwen/Qwen3.6-27B ~/models   # path optional with the env var
uv run llm-preserver show @acme/tiny-chat-q4 ~/models
uv run llm-preserver show https://github.com/ggml-org/llama.cpp ~/models
```

`--json` writes the same facts as one JSON object, for each kind of target
([`json-output.md`](json-output.md#show-llm-preservershow1)).

Given a model id, prints everything archived for one model: artifacts,
per-file provenance and hashes, pinned commits, license, source repos,
the archived repos deriving from it, and every pairing that references
any of its files (as primary or as a companion in another model's
pairing):

```text
Pairings referencing this model:
- acme/tiny-chat-GGUF/2026-12-11-llama.cpp  proven
  last test: pass 2026-12-11 (1 result)
  engine: https://github.com/ggml-org/llama.cpp @ <40-hex-sha>
  primary: gguf/tiny-chat-Q4_K_M.gguf
  projector: gguf/mmproj-F16.gguf
```

A record with sharded weights also gets a `Shard sets:` block, one line per
set, complete ones included (spec 0041):

```text
Shard sets:
- gguf/tiny-chat-Q8_0-*.gguf: 8/9 shards (split.count), missing 8; no pairing names it (if the gap is meant, 'pair add --note' can record why)
- model.safetensors.index.json: 46/46 shards (safetensors index)
```

A partial set's line ends with the pairing that uses it, if any, and that
pairing's note follows (see
[Incomplete shard sets](#incomplete-shard-sets)). A produced version lists its
sets under `shard sets:`.

Each pairing shows its state, `proven` or `recorded` (with
`, closure incomplete` when that applies), and a `last test:` line:
`last test: <outcome> <date> (<n> results)` for the newest result by
start time, with `<n>` counting the readable results, or
`last test: none`; `, <n> unreadable` is added when some result files
could not be read (see [pair test](#test-results)).
Only this model's files are listed under each pairing, by role, then an
`advisory:` line for each of this model's shard sets the pairing
[names only in part](#naming-only-some-shards-of-a-set). A
pairing filed under this model that cannot be read is listed as
`- <owner>/<repo>/<id>  unknown (unreadable)`, and one with a newer
schema as `- <owner>/<repo>/<id>  newer pairing`. The section is
absent when no pairing references the model and none filed under it
is unreadable; a note follows when some pairings could not be read.

Given a URL (anything containing `://`), prints that declared engine
source: its path, a `size:` line (the size on disk, `missing` when
the bare repo is gone or cannot be read, or `unknown (<reason>)` when
it cannot be measured), when it was added and last synced, a
`last sync failed: <date>: <error>` line when a failure is recorded,
and each
pin with its submodule link count, unresolved links, and the pairings
using that commit (as `engine` or `dependency`, each with its state
word, `proven` or `recorded`, and no test line), or `unpaired`. When
`pairings/` cannot be read, each pin says `pairings unknown` instead
of `unpaired`, and a note follows.
Pairings on a commit with no pin record are listed after the pins, so
nothing using the source is hidden. A URL the [URL rules](#url-rules)
refuse, or one not declared in `sources.json`, exits 1.

Given a produced id (`@NAMESPACE/NAME`), prints every version of it
(see [admit](#admit--archive-a-model-you-made-with-its-recipe)), in
order. Each version shows its recipe SHA-256, the pinned inputs (an
input from another produced version names that version and its recipe
SHA-256), the tool URL and commit, the command (multi-line commands
keep their lines), the configs, the auxiliary inputs with their sizes
and either `stored  recipe/auxiliary/<name>` or `not stored`, the
`reproducible` claim, the note, the input licenses as the recipe
carries them (`via` a produced input when carried through one), and
the version's files with sizes and SHA-256s. When the version carries
license files (spec 0038), a `license files:` block under the input
licenses lists each with its model, its path in that model's record, its stored
path, and `via @NAMESPACE/NAME/v<N>` when it was carried through a
produced input:

```text
  input licenses:
    acme/tiny-chat: apache-2.0
    license files:
      acme/tiny-chat  gguf/docs/acme--tiny-chat/LICENSE  recipe/licenses/acme--tiny-chat/gguf/docs/acme--tiny-chat/LICENSE
```

After the input licenses, a `lineage:` block (spec 0039, ADR 0006
rule 5) walks the version's recipes back to the hub: each input on its
own line, a produced input followed by its own inputs one level deeper,
until every branch ends at a hub model file (a root). A two-hop chain:

```text
  lineage:
    @me/coder-q4 v1
      @me/coder-merge v2  hf-snapshot/model-00001-of-00002.safetensors
        acme/coder-base  hf-snapshot/model-00001-of-00002.safetensors  hub-verified
        acme/coder-instruct  hf-snapshot/model-00001-of-00002.safetensors  not hub-verified (hashed-locally)
  lineage: complete, but 1 root file(s) are not hub-verified
  (checked from records and sizes; run verify --repo on each id above to re-hash)
```

Each step is checked as `verify` checks one input: the file is in its
record at the pinned SHA-256 and on disk at its recorded size, and for
a produced input, the version is archived, its `recipe.json` still
hashes to the SHA-256 its record holds, and that SHA-256 equals the
recipe's pin. A failed check prints `problem:` under the input, in
`verify`'s words, and the walk does not go below it. A root says
`hub-verified` when its record marks the file `verified` (its SHA-256
matched a hub-declared hash at pull time), else `not hub-verified
(<provenance>)`, or `not hub-verified (unknown)` for an older record
with no per-file provenance. The shown version gets the same checks as
a produced input (its `recipe.json` still hashes to the SHA-256 its
record holds); if they fail, its `problem:` prints under its own line
and nothing below it is walked. An input whose target does not parse
(only a hand-edited or newer recipe holds one) is a `problem:`, not a
crash, and so is a step whose directory cannot be read (`problem:
cannot read ...`). The walk covers the recipe chain, not the shown
version's own output files: the `files:` block lists those, and
`verify --repo` checks them. Other lines:

- `not checked: its version needs a newer reader (...)`: the input's
  version needs a newer tool; the walk does not go below it.
- `note: was replaced; the pinned bytes are kept as superseded copy
  <path>`: a root replaced by `pull --replace` still has the pinned
  bytes.
- `(see above)` after an input: that version was already expanded
  higher in the same tree, so it is not repeated (its own checks still
  run).
- `problem: cycle: @NAMESPACE/NAME vN is already on this path`: only a
  hand-edited recipe can make one; the walk stops there.

The verdict is the first of these that applies: `broken (P
problem(s))`, `not fully checked (U step(s) need a newer reader)`,
`complete, but K root file(s) are not hub-verified`, then `unbroken back
to hub hashes (N step(s), R hub root(s))`. The caveat line
under it is literal: the walk reads records and file sizes and never
hashes a model file; it re-hashes one small `recipe.json` per distinct
version.
To re-hash the chain, run `verify --repo` on each id in the tree:
`verify --repo` on the shown id re-hashes only its own files, and
checks its direct inputs from records and sizes as the walk does.
`show` exits 0 whatever the walk finds: it reports; branch on
`verify`'s exit codes.

A version this tool cannot read is listed as `unreadable`, or as
`newer, not shown` when it needs a newer tool, with the reason, and
has no lineage block.

Under each version, a `pairings:` block lists the pairings that use
any file of that version, wherever they are filed (under the produced
id, or under a hub model that pairs it as a companion), each in the
hub form above, with only that version's files listed by role
(spec 0037):

```text
  pairings:
    - @acme/tiny-chat-q4/2026-12-12-llama.cpp  proven
      last test: pass 2026-12-12 (1 result)
      engine: https://github.com/ggml-org/llama.cpp @ <40-hex-sha>
      primary: gguf/tiny-chat-Q4_K_M.gguf
```

A version no pairing uses reads `pairings: none`, and `pairings:
unknown` when `pairings/` cannot be read. Pairings filed under the id
that cannot be read are listed once after the versions, under
`Pairings filed under this id that could not be read:`, since any of
them may use any version. A hub model's `show` lists a pairing that
uses a produced companion as it lists any pairing.

A malformed id, or one the archive does not hold (spelled
exactly), exits 1, as an unknown model id does.

Every form only reads.

## verify — audit the archive against its records

> **Flag rename (ADR 0003).** Scoping is `--repo OWNER/REPO`, matching
> what a model directory now is. `--model` is still accepted so an
> existing cron line keeps working; it prints a one-line note naming
> `--repo`. Passing both is exit 2.

```bash
uv run llm-preserver verify ~/models          # full audit: re-hash everything
uv run llm-preserver verify                   # same, archive from $LLM_PRESERVER_ARCHIVE
uv run llm-preserver verify --quick           # existence + size only, seconds not hours
uv run llm-preserver verify --repo Qwen/Qwen3.6-27B    # one repo, not the whole shelf
uv run llm-preserver verify --staging         # only: any abandoned downloads? (instant, no hashing)
uv run llm-preserver verify --json            # the same audit as one JSON object
```

`--json` works with every form and gives the same exit code
([`json-output.md`](json-output.md#verify-llm-preserververify1)). The object
is written at the end; progress goes to stderr as JSON lines, with or without a
terminal. An interrupted run still writes what it had checked.

The whole-archive drift detector (spec 0009), BagIt-style: each
model's record enumerates its *expected* files, and verify checks disk
against it — existence, then size, then a full SHA256 re-hash, in that
order, so a missing or truncated file is caught without paying for a
hash. Fully offline; it never contacts the hub.

One result line per model (valid models included — an audit should
read as "everything was checked"), with per-file detail lines under
any model that drifted, then an archive-wide totals summary. Run
interactively, verify also shows live progress on stderr — a
`checking <model> (N files, X GiB recorded)` line as each model
starts, and an in-place `hashing <file>: 12.4 GiB / 28.9 GiB` counter
while a large file streams through the hash — so a long run never
looks hung. Piped or cron runs get none of this: without a terminal
on stderr the output is exactly the report below, nothing more. The
categories:

- **valid** — every recorded file exists and re-hashes to its recorded
  SHA256.
- **complete** — every recorded file exists at its recorded size, but
  nothing was hash-validated: every `--quick` result caps out here,
  and so does a full run over a record that carries no hashes at all
  — "valid" is never claimed
  for a model whose digests were not actually checked.
- **incomplete** — recorded files are missing from disk (each is
  named). `remove` updates the record whenever it deletes, so a
  recorded-but-missing file is never its doing — this means an
  out-of-band deletion (a manual `rm` inside the archive) or a partial
  copy.
- **invalid** — everything is present, but at least one file's size or
  hash disagrees with the record (expected and actual are shown), or a
  file could not be read. Bitrot, tampering, or a failing disk.
- **unmigrated** (layout, *appended* to the fixity verdict) — the
  directory holds another repo's files, so path, `hub_id`, and
  `source_repo` do not all agree (ADR 0003). It reads as
  `valid, unmigrated` rather than replacing the fixity word, because
  "did the bytes check out" and "is this in the right place" are
  different questions and one must not erase the other. Nothing is
  damaged; the line names the offending repo and `migrate` as the fix.
  Exit 1 — a scheduled verify goes red until the layout is converted —
  but **drift outranks it**: a model that is both drifted and
  unmigrated still exits 5, with both words on its line.
- **unhashed** (per-file, informational) — the record carries no
  SHA256 for the file; existence and
  size are still checked.
- **unrecorded** (per-file, informational) — on disk but in no record:
  something was hand-copied in. The tool's own generated files
  (`model-record.json`, `MODEL-RECORD.md`, `manifest-sha256.txt`) are
  exempt.
- **advisory** (per shard set, informational) — the record names only
  some of a sharded weight's files, or names it cannot count, or names that
  contradict the set's own count (spec 0041). It never changes the verdict or
  the exit code: a recorded file missing from disk is `incomplete`, while a
  shard that was never archived is only an advisory. For a partial set it
  also [names the pairing that uses it](#incomplete-shard-sets), or points to
  `pair add --note`.

Verify is read-only over payloads and records. Its one write is
`manifest-sha256.txt` in each model directory: a regenerable,
`sha256sum -c`-compatible sidecar (also written by `pull`), refreshed
on every full run for every model with a readable record — drifted
models included, since the manifest derives from the record, which
remains the source of truth. A stale sidecar left by an older pull is
overwritten. `--quick` writes nothing. When the sidecar cannot be
written (a read-only-mounted archive, a full disk), verify prints a
per-model "manifest not refreshed" warning on stderr and keeps going —
the payload verdict and the exit code are unaffected, so a
deliberately read-only mount still verifies. The sidecar means fixity
stays checkable with coreutils alone:

```bash
cd ~/models/models/Qwen/Qwen3.6-27B && sha256sum -c manifest-sha256.txt
```

On an archive whose marker `schema_version` is newer than the tool (a
read the [read gate](#init--create-an-archive) allows), a full run
leaves every sidecar as it is and prints
`note: manifests not rewritten: ...`. A read must not write files in a
format the tool may not know.

### Engine sources

When the archive has a `sources/` directory (see
[sources](#sources--archive-engine-source-repos)), a whole-archive
`verify` also checks every repo `sources.json` declares, after the
model audit, and prints one line per repo:

```text
source https://github.com/ggml-org/llama.cpp  intact (2 pin(s))
1 source(s): 1 intact
```

- The stored path must be `sources/<host>/<owner>/<repo>.git` made of
  real directories, and the bare repo must exist.
- Its config must pass the [repo-config check](#the-repo-config-check),
  before any other git call.
- It must pass `git fsck`.
- Every pin `sources.json` records must have its
  `refs/llm-preserver/pinned/<sha>` ref, pointing at that commit, with
  the commit object present. The object the ref names must itself be
  a commit: a ref on an annotated tag object is a problem.

Each problem is printed under its repo, naming the pin when it is
about one. **Any source problem makes `verify` exit 5**, as model
drift does. Repo directories under `sources/` that nothing declares
are listed as `undeclared` and left in place. Like unrecorded files in
a model directory, they do not change the exit code.

Two more kinds of line are information, never a problem, and never
change the exit code:

- **A pin ref `sources.json` does not record.** A `sources pin`
  stopped after writing `refs/llm-preserver/pinned/<sha>` but before
  recording it leaves one. The line gives the command that finishes
  the pin: `llm-preserver sources pin <url> <sha> <archive>`.
- **A recorded pin with unresolved submodule links.** One line per such
  pin, with the count; `sources list` shows each link and its reason.

- `--quick` skips `git fsck` (the slow part on a large repo) but still
  checks every pin.
- `--repo` audits one model and skips sources: they are archive-wide.
- `--staging` skips sources.
- An archive with sources and no models still runs the source checks
  (`no models (engine sources only)`, or `no models (engine sources
  and pairings)` when it also holds pairings); an archive with no
  `sources/` verifies exactly as before.
- An archive with pairings but no models and no `sources/` still
  checks the pairings (`no models (pairings only)`); every file they
  name is then reported missing. Only an archive with none of the
  three prints `archive is empty`.
- The source checks read only: no fetch, no write. They need `git`
  2.32 or newer.
- A repo git cannot check (git missing or too old, or a `git fsck`
  that hits its 6-hour limit) is printed as `not fully checked` with
  the reason, by name, and the remaining repos are still checked; its
  pins are still checked after an fsck timeout. If no repo has a
  problem, `verify` then exits 3; any problem still exits 5.
- `sources.json` unreadable, invalid, or newer than the tool: exit 1,
  never 5.

### Pairings

When the archive has a `pairings/` directory (see
[pair](#pair--record-which-engine-commit-ran-which-model-files)),
`verify` checks every pairing after the model audit and the engine
sources, and prints one line per pairing, with each problem indented
under it:

```text
2 pairing(s): 1 intact, 1 with problems
pairing acme/tiny-chat-GGUF 2026-12-11-llama.cpp  intact
pairing acme/other-GGUF 2026-12-11-llama.cpp-2  1 problem(s)
  primary file acme/other-GGUF/gguf/other-Q4_K_M.gguf: gguf/other-Q4_K_M.gguf is not on disk
```

For each pairing:

- `pairing.json` parses as a pairing this tool reads (schema 1, or
  schema 2 when it holds a produced file).
- Each pinned engine and dependency commit is still a declared source
  whose bare repo exists, passes the
  [repo-config check](#the-repo-config-check), and holds the commit.
- Each referenced model file is still in its model's record with the
  SHA-256 the pairing pins, and on disk as a regular file at its
  recorded size. No file is hashed here: the model audit above is
  what re-hashes payloads.
- Each produced file (spec 0037) is checked as a recipe input from a
  produced version is: its version must still exist with a readable
  record, the version's recipe must still hash to the SHA-256 the
  pairing pins (the recipe is small and is re-hashed, also under
  `--quick`), and the file must be in that version's record with the
  pinned SHA-256 and on disk at its recorded size. A mismatch or a
  missing version is a pairing problem, named
  `<role> file @NAMESPACE/NAME/v<N>/PATH: ...`.

**Any pairing problem makes `verify` exit 5**, naming the pairing, as
model drift does. An unparseable `pairing.json` is a problem too.
These lines are information and do not change the exit code on their
own:

- **`closure incomplete`** on a pairing's line: its engine or a
  dependency pin lacks its full submodule closure in `sources.json`
  (`sources list` shows the links).
- **A replaced file whose bytes are still archived.** After
  `pull --replace` of a paired file, the path holds new bytes, but the
  superseded copy still holds the pinned SHA-256. If that copy is on
  disk at its size, the pairing is intact, and a `note:` line names
  the copy. If no superseded copy holds the pinned bytes, it is a
  problem.
- **An `advisory:` line** under a pairing: it
  [names only some shards](#naming-only-some-shards-of-a-set) of a set.
  The line gives the ones it does not name and whether each is archived.
  The pairing stays `intact`.

Other outcomes:

- A `pairing.json` that needs a newer tool to read (its
  `min_reader_version`, or without one its `schema_version`, is newer
  than this tool) is reported as `newer than this tool, not checked` and exits 1 (upgrade
  llm-preserver), unless something else exits 5. It is never called
  corrupt.
- A commit git cannot check (git missing, too old, or timed out) is
  printed as `not fully checked`; if no pairing has a problem, `verify`
  exits 3.
- A produced file whose version needs a newer reader cannot be
  checked, so the pairing is printed as `not fully checked`, with a
  `not checked:` line naming the file and the schema that is too new,
  and the summary does not count it intact; if no pairing has a
  problem, `verify` exits 3 (upgrade llm-preserver to check it). This
  holds under `--repo` of a hub model too, where that version itself
  is not checked at all.
- `--quick` keeps every pairing check: none of them hashes payload
  bytes.
- `--repo OWNER/REPO` (or `--repo @NAMESPACE/NAME`) checks only the
  pairings filed under that id (unlike engine sources, which `--repo`
  skips).
- `pairings/` itself a symlink, or a `sources.json` that cannot be
  read or is newer while a pairing needs it: `error: pairings not
  checked`, exit 1 unless something else exits 5.
- `--staging` skips pairings, as it skips everything else.
- An archive without `pairings/`, or a `--repo` model with no
  pairings, prints nothing here. The checks only read: no fetch, no
  write.

### Produced versions

When the archive holds produced versions (see
[admit](#admit--archive-a-model-you-made-with-its-recipe)), `verify`
checks each one after the model audit and prints one line per version,
with each problem indented under it:

```text
2 produced version(s): 1 intact, 1 with problems
@acme/tiny-chat-q4 v1  intact
@acme/tiny-chat-q4 v2  1 problem(s)
  gguf/tiny-chat-Q4_K_M.gguf: ...
```

For each version:

- Each output is checked against the version's record as hub payload
  is: existence, size, then a full re-hash (`--quick` stops at size).
- `recipe/recipe.json` must hash to the SHA-256 the record holds, and
  each file in `recipe/configs/` to the SHA-256 the recipe pins. These
  are small and are hashed under `--quick` too.
- `manifest-sha256.txt` must match the record.
- Each copy the recipe stores (spec 0038) must be on disk as the
  recipe pins it. A stored aux input (`recipe/auxiliary/<name>`) is checked
  like an output: size under `--quick`, a full re-hash otherwise, with
  progress. A license copy (`recipe/licenses/...`) is small and is
  hashed every time, `--quick` included. A missing, resized, or changed
  copy is drift, named by its path.
- Nothing unrecorded may sit inside the version: a file under
  `recipe/` that the recipe does not name (an extra file in
  `recipe/auxiliary/` or `recipe/licenses/`, say) is drift too. Unlike a hub model,
  where an unrecorded file is only reported, a version never changes,
  so anything extra in it is drift. OS metadata files are the
  exception (see below).
- Each recipe input must still be archived with its pinned SHA-256 and
  on disk at its recorded size. An input from a produced version also
  needs that version's recipe SHA-256 to match the pin. After
  `pull --replace` of an input, a superseded copy that still holds the
  pinned bytes keeps the version intact, with a `note:` line naming
  the copy.
- The tool commit must still be a declared source whose bare repo
  holds the commit, as for pairings.

Anything else under `models/@NAMESPACE/` is a stray and is drift too,
printed as `models/<path>  not a produced id or version directory
(drift)`: a Finder copy such as `v2 copy/`, a zero-padded `v01/`, a
symlink, a loose file at the namespace or id level, or an id directory
whose name breaks the id rule. `verify` does not read inside a stray
and never moves or deletes it; rename or remove it by hand. Under
`--repo @NAMESPACE/NAME` only that id's directory is looked at.

**OS metadata files are notes, not drift.** Finder and Explorer write
`.DS_Store`, `Thumbs.db`, and `._<name>` (AppleDouble) files into any
directory someone browses, a network share included. Such a file
inside a version (at any depth) or loose in `models/@NAMESPACE/` or
`models/@NAMESPACE/NAME/` is printed on a `note:` line (`<path>: an OS
metadata file, not part of the version (not drift)` under its version,
or `note: models/<path>  an OS metadata file (not drift)`) and does not
change the exit code. Only regular files with exactly those names (or a
`._` prefix) qualify; a symlink by that name, or a look-alike such as
`DS_Store` or `Thumbs.db.bak`, is still drift. `remove --version`
removes them with the version.

An input from a produced version whose record or recipe needs a newer
tool is not checked: the version that takes it reads `not fully
checked`, with the reason, and if nothing else has a problem `verify`
exits 3 (spec 0038). The input's own version is reported as newer only
when it is in scope; under `--repo` of the taking id it is not looked
at, so the exit 3 is what keeps the run from reading intact.

**Any problem or stray makes `verify` exit 5.** `verify` never writes anything
inside a version, the manifest included. A version whose record or
recipe needs a newer tool is reported as `newer than this tool, not
checked` and exits 1, unless something else exits 5. A tool commit git
cannot check (git missing, too old, or timed out) is printed as `not
fully checked`; if no version has a problem, `verify` then exits 3.
`--repo @NAMESPACE/NAME` checks only that id's versions and the
pairings filed under it (and skips the hub models, sources, and other
pairings); a hub `--repo` skips produced versions. An unknown `@` id exits as an unknown hub model does.
`--staging` skips this section.

### Abandoned downloads (`--staging`)

A pull stages into `.staging/<owner>/<repo>/`, and only after every
file has moved into `models/` and the record is written does it delete
that directory. An interrupted pull — Ctrl-C, a crash, a dropped link —
therefore leaves partial bytes in `.staging/` and writes no record.
Because the audit above checks only what each record *lists* under
`models/`, and `.staging/` is a sibling of `models/`, a half-finished
download is otherwise invisible: an archive-wide `verify` can report
"all valid" while gigabytes of an abandoned pull sit forgotten in
staging (spec 0012).

Detecting a leftover is just the presence of a non-empty
`.staging/<owner>/<repo>/` directory — no record, no `models/` walk,
no hashing. So finding them never needs a hash run:

```bash
uv run llm-preserver verify --staging                       # list abandoned downloads, then stop
uv run llm-preserver verify --staging --repo Qwen/Qwen3.6-27B    # scope to one
```

`--staging` skips the recorded-file audit entirely and prints one line
per leftover — `<owner>/<repo>  4.5 KiB, 2 partial files`, sorted by
id — or `no abandoned downloads in .staging/` when clean. It is
near-instant regardless of archive size, writes nothing (not even the
manifest sidecar a full run refreshes), and always exits 0: a leftover
is an incomplete acquisition you chose to interrupt, not corruption of
preserved data. The size and file count cover the *whole* staging
directory — including huggingface's own `.cache/huggingface/`
bookkeeping and the in-progress `.incomplete` blob — because the point
is to surface every incidental byte the record-based audit can't see and
let you decide; it does not try to separate downloaded payload from hf's
client-side scratch. One leftover is *not* an interrupted acquisition:
a successful pull whose final staging cleanup was refused leaves a few
KiB of pure client bookkeeping behind, and it is counted here like any
other (see `pull` → "When the cleanup itself cannot finish"). A tiny
byte total with a file count near the repo's is the tell, and clearing
it is a manual `rm` — nothing in the tool removes it. A second is not
one either: a capped pull that deferred files over 50 GB keeps its
staging folder when one of those files is already complete there (an
earlier uncapped pull of that repo staged it), so the uncapped
follow-up can reuse it (see `pull` → "Capping download speed"). It
lists a size near that file's. Resolve it by running the uncapped
command the capped pull printed, **never with `remove`**, which would
delete the archived model too. `--quick` is a
no-op alongside `--staging` (the scan never hashes anyway). Under `--staging` the `--repo` id namespace is
the staging tree, not `models/` — a first-ever interrupted pull has no
model directory at all — so an unknown `--repo` lists the ids present
in `.staging/`.

A plain `verify` (full or `--quick`) never *fails* on a leftover, but it
does not stay silent either: when `.staging/` holds abandoned downloads
it prints a one-line footer —
`note: 2 abandoned downloads in .staging/ — run 'verify --staging'` —
after the audit summary, with the exit code unchanged (the footer
prints even when the audit itself exits 5 for drift). With `--repo`
set, the footer counts only that model's leftover.

Resolving a leftover uses commands that already exist, and the scan
prints the id both need: resume the original
`pull <owner>/<repo> …` (staging is reused, so completed shards are
not re-fetched), or discard it with `remove <owner>/<repo>` (which
clears a staging-only leftover even when no `models/` directory exists,
and **also deletes the archived model when one exists**, so check
`status` first).
One caveat: a pull running *right now* also has content in `.staging/`,
and the scan lists it like any other leftover. A leaf holding
`.llm-preserver-pull.json` belongs to a pull that is running, or one
that was hard-killed before it could clean up (see
[Running pulls in parallel](#running-pulls-in-parallel)). For a clean
report, run `--staging` when no pull is in flight.

Exit codes are the cron contract — a scheduled run needs no output
parsing:

| Code | Meaning |
| --- | --- |
| 0 | clean — every checked model valid or complete; unhashed/unrecorded findings, shard-set advisories, undeclared source directories, `closure incomplete` and superseded-copy notes on pairings, abandoned-download (`.staging/`) notes, and manifest-refresh warnings are informational and do not change the code. An empty archive also exits 0, saying so explicitly. `--staging` always exits 0 (or 1/2 for a bad path/`--repo`) |
| 1 | archive/usage — path is not an archive; a marker whose `min_reader_version` is newer than the tool; malformed `--repo` syntax; a directory whose layout is `unmigrated` (ADR 0003); `sources/sources.json` unreadable, invalid, or newer than the tool; a `pairing.json` newer than the tool, or a `pairings/` that is a symlink; a produced version whose record or recipe is newer than the tool |
| 2 | user input — `--repo` names no archived model (the error lists the archive's model ids so a typo self-corrects). The CLI framework's own usage errors — a missing path with no `LLM_PRESERVER_ARCHIVE` set, an unknown flag — also exit 2, so treat 2 as "fix the invocation", not specifically "unknown model" |
| 3 | local environment — a source repo, a pairing's commit, or a produced version's tool commit could not be checked: `git` is missing or older than 2.32, or a git call timed out; or a pairing's produced file, or a produced version's recipe input, could not be checked because the version it comes from needs a newer reader (upgrade llm-preserver). Each such repo, pairing, or version is named, and the others are still checked |
| 5 | integrity — drift found: any model incomplete, invalid, missing its record, or with an unreadable record or payload file; any engine-source problem (a missing bare repo, an altered config, a failed `git fsck`, a missing or wrong pin, a pin ref on a tag object); or any pairing problem (an unparseable `pairing.json`, a commit no longer in `sources/`, a file no longer recorded with the pinned SHA-256 or not on disk at its size); or any produced-version problem (an output missing or changed, a recipe, config, manifest, stored aux copy, or license copy that no longer matches, an unrecorded file inside a version, an unreadable version, a recipe input or tool commit no longer archived as pinned), or any stray under `models/@NAMESPACE/` that is no valid id or `v<N>` directory (an OS metadata file such as `.DS_Store` is a note, not drift). 5 outranks 1 and 3 |
| 130 | interrupted — Ctrl-C; the in-progress model's sidecar is untouched |

A full run re-reads every archived byte, so it is disk-bound: figure
roughly 2.5 hours per terabyte over gigabit to a NAS, much faster on
local storage. `--quick` catches deletion and truncation (not bitrot)
in seconds and suits a pre-backup sanity pass; the full run is the
quarterly fixity check.

## migrate — convert an archive to one directory per source repo

Archives created before ADR 0003 name each directory for the *original*
model and file third-party quants underneath it. `migrate` converts
such an archive to one directory per source repo. It is the only
supported way to do that: a hand-moved directory leaves the record
claiming an identity its path no longer matches, and the manifest
sidecar hashes the record, so `verify` would call it invalid forever.

**Nothing is re-downloaded and nothing is re-hashed.** Paths *inside*
an artifact do not change, so every recorded digest stays true; the
manifests are regenerated from the record. In place, the moves are
renames, so a large archive converts in minutes rather than the hours a
copy would take.

```bash
# see exactly what would move, changing nothing:
uv run llm-preserver migrate ~/models --plan

# rehearse on one model, into a throwaway copy the original never feels:
uv run llm-preserver migrate ~/models --to /tmp/mig-test --repo zai-org/GLM-4.7-Flash

# convert for real (preview, then a y/n):
uv run llm-preserver migrate ~/models
```

- `--plan` — print the conversion and exit. Names every directory, its
  target, the bytes that move, each empty directory that will be
  removed, and any collision that would block the run.
- `--repo OWNER/REPO` — convert (or copy) only this directory;
  repeatable. Naming a directory the archive does not hold is exit 2,
  never a silent no-op.
- `--to ROOT` — write a converted **copy** at `ROOT` and leave the
  source untouched. The reversible mode; combine with `--repo` to
  rehearse on one model. Bytes are copied, never hardlinked. The copy
  holds hub models only: `sources/` (engine source repos),
  `pairings/`, and produced versions (`models/@NAMESPACE/...`) are
  **not** copied, and a new destination archive gets marker
  `schema_version` 2, not 3 or 4. A copy of the whole archive names
  each produced id it leaves out as `@NAMESPACE/NAME: not copied`.
  Copy them by other means if the copy needs them.
- `--yes` — skip the confirmation, never the disclosure. A
  non-interactive run *without* it refuses (exit 2) rather than act on
  a piped answer.

**Safety properties worth knowing.** The run refuses as a whole — never
half-converts — on a collision, an unreadable record, an artifact with
no recorded `source_repo` (unless it is a local derivative, below), or a
recorded path that resolves outside its directory. It is idempotent and resumable: the plan is derived from
disk, so an interrupted run is finished by running it again, and a
converted archive reports nothing to do. The only deletion it performs
is `os.rmdir` on a directory the move emptied — which fails rather than
recursing if anything remains, and is named in the preview first. No
payload file is ever unlinked; bytes leave a directory by moving out of
it.

**A v1 archive must convert before it accepts new content.** `pull` and
`remove` refuse with exit 2, naming `migrate` and the count; `sources
add`, `sync`, and `pin` refuse with exit 1, with `migrate` in `next`.
`status`, `show`, and `verify` keep working throughout, so the
archive stays inspectable while you decide.

`migrate` raises the marker to `schema_version` 2 (the `models/`
layout version) and never higher, and it never lowers one: migrating
an old archive does not stamp marker 3, so `v0.1.0` can still open it.

**Produced versions are skipped.** The `@NAMESPACE/NAME/v<N>/`
directories [`admit`](#admit--archive-a-model-you-made-with-its-recipe)
writes are already in the current layout, so an in-place `migrate`
never plans a move for one.

**Models you made yourself stay where they are.** A local quant, LoRA,
or merge has no hub repo, so its artifact records `source_repo: null`.
If its entry in `model-record.json` also says `"local_derivative":
true` (the JSON boolean; `"true"` or `1` do not count), `migrate`
treats the record's own id as its home and never moves its files.
Other artifacts in the same record still migrate as usual. Without the
flag, a missing `source_repo` refuses the run as before. A flagged
artifact that *also* records a `source_repo` is refused too, naming the
directory: put an upstream URL in a field such as
`conversion_source_repo` instead. The tool never writes this field;
add it by hand to a record you produced. A later `pull` into the same
record never merges hub files into a flagged entry; it adds its own.
For a model you make now, [`admit`](#admit--archive-a-model-you-made-with-its-recipe)
is the supported path: it files the model under an `@NAMESPACE/NAME`
id with a recipe, and needs no hand-edited record.

**An archive that is already converted but still says marker 1** (its
directories need nothing, but the marker was never raised) is not a
dead end: an in-place `migrate` with nothing to move prints "nothing
to migrate", then raises the marker to 2 behind the usual confirmation
(`--yes`, or the y/n). `--plan` only says the marker would be raised;
`--repo` never raises it. This is the step the `sources add` hint
("run 'llm-preserver migrate'") points at. If a directory still reads
as unmigrated but migrate cannot move it (for example a record whose
`hub_id` disagrees with its directory), the marker stays put: `--plan`
names those directories, and a real run names them and exits 1 rather
than claiming a raise. A marker write that fails (a read-only share)
also exits 1.

## remove — delete a model, or some of its files, from the archive

```bash
uv run llm-preserver remove Qwen/Qwen3.6-27B ~/models          # the whole model
uv run llm-preserver remove Qwen/Qwen3.6-27B                   # archive from $LLM_PRESERVER_ARCHIVE
uv run llm-preserver remove Qwen/Qwen3.6-27B --include '*Q4_K_M*'  # one quant, keep the rest
uv run llm-preserver remove Qwen/Qwen3.6-27B --yes             # scripted: skip the prompt
uv run llm-preserver remove @acme/tiny-chat-q4 --version 2     # one produced version, whole
```

The archive's one sanctioned deletion path (spec 0010) — the "delete"
in the tool's create/read/update/delete cycle. Hand-`rm` inside the
archive lets the record and directory drift apart and silently strands
interrupted-pull staging; `remove` keeps the record, the on-disk files,
and the staging leftovers consistent. It never touches the hub and
never deletes anything outside the named model's directory and its
staging sibling.

Two granularities:

- **Whole model** — `remove <owner>/<repo>` deletes the model
  directory (record, rendered markdown, manifest, all payload) and the
  model's `.staging/<owner>/<repo>` leftovers if any. A model that
  exists *only* as staging leftovers (an interrupted pull that never
  completed, invisible to `status`) is removable the same way — remove
  reports there is no archived model and offers to clear the staging
  directory. A model whose record is missing or unreadable is still
  removable: the preview falls back to a filesystem-derived file count,
  so degraded metadata never leaves a model stuck.
- **Pattern-scoped** — `remove <owner>/<repo> --include '<pattern>'`
  deletes only the matching payload files, drops their entries from the
  record (an emptied artifact and its now-empty format directory go
  too), and regenerates `MODEL-RECORD.md` and `manifest-sha256.txt`, so
  `verify` reports `valid` afterward. This is the quant-swap and
  shed-the-master path.

`--include` uses the same fnmatch language as `pull --include`
(repeatable, case-sensitive, union of patterns), with two differences
worth internalizing:

- It matches the **archived** paths `show` lists (format-dir-prefixed —
  `gguf/…`, `hf-snapshot/…`), not the hub repo's filenames that `pull`
  matches. A floating pattern like `*Q4_K_M*` (what the pull resume
  hint prints) matches in both; a pattern anchored at a hub filename's
  start does not match on remove.
- Pull's "documentation always rides along" rule does **not** carry
  over — remove deletes exactly what matches, and a doc file is neither
  auto-included nor protected.
- A pattern matching **every** archived file is refused, pointing at
  plain `remove` — pattern mode never empties a model silently. A
  pattern matching **nothing** is a user error (exit 2, the pattern
  echoed). Files on disk that no record lists (`verify`'s `unrecorded`
  class — stranded junk, or the leftovers of an interrupted pattern
  removal) match patterns too, so re-running the same command finishes
  an interrupted one.

Behavior worth knowing:

- **The preview is the safety mechanism.** Deletion is permanent —
  there is no trash can or undo. Every run prints what it will delete
  (formats, file counts, sizes — the same human sizes as `status` —
  and the staging directory when present) before asking to confirm.
- **`--yes` skips the question, not the disclosure.** The full preview
  still prints, then a result line naming what was deleted, so a
  script's log carries the audit trail. The prose is not promised
  machine-parseable; exit codes are the scripting contract.
- **Non-interactive means `--yes`.** Because the delete is
  irreversible, a run with no terminal on stdin refuses (exit 2) unless
  `--yes` is passed — a piped or inherited `y` is not accepted as a
  stand-in for a human. Scripts and cron jobs opt in explicitly with
  `--yes`; interactive terminals get the normal prompt.
- **Deletion is crash-safe by ordering.** Whole-model removal deletes
  the record first, so an interrupt leaves an unrecorded directory
  `status`/`verify` already surface (and a re-run finishes) — never a
  record naming missing files. Pattern removal writes the updated
  record first, so an interrupt leaves informational `unrecorded`
  strays a re-run of the same command sweeps up.
- **Ctrl-C during deletion** exits 130 and prints the exact re-run
  command as the final line (absolute archive path, quoted patterns,
  no `--yes` — the re-run earns its own preview). There is no separate
  resume state; the same invocation finishes the job.
- **Live progress on a TTY.** Run interactively, remove prints one
  `removing <file>` line per file on stderr (removal over a slow mount
  should not look hung). Piped or cron runs get none of it: stdout
  stays byte-identical to a progress-free run.
- **Paired files are never removed** (spec 0033). Before the preview,
  `remove` reads `pairings/`. If any pairing references a file the run
  would delete, the whole run is refused at exit 2, naming each
  pairing, and nothing is deleted, whole-model or pattern alike. A
  file counts as referenced by its path, or by its SHA-256: after
  `pull --replace`, the superseded copy that still holds the bytes a
  pairing pins is protected too. There is no `--force`; a paired file
  stays until a later spec adds pairing retirement. `pair list` shows
  which pairings name the model.
- **Fail closed on an unreadable pairing.** If any `pairing.json` cannot
  be read, or is newer than the tool, `remove` cannot prove a file is
  unreferenced, so it refuses at exit 1, naming each such pairing, and
  deletes nothing. A `pairings/` that is a symlink is refused the same
  way.
- **Recipe inputs are never removed** (spec 0036). `remove` also reads
  every produced version's recipe. If a recipe pins a file the run
  would delete, by its path or by its SHA-256 (a superseded copy
  included), the whole run is refused at exit 2, naming each pinning
  version as `@NAMESPACE/NAME v<N>`, and nothing is deleted. Remove the
  pinning versions first. If any version's record or recipe cannot be
  read, or is newer than the tool, `remove` refuses at exit 1 and
  deletes nothing, as for an unreadable pairing.
- **A shard a pairing leaves out needs a flag** (spec 0042). When a
  pairing names some shards of a set, `remove` refuses at exit 2 to
  delete an archived shard of that set the pairing does not name, and
  lists each pairing and shard. `--yes` does not override it. The tool
  cannot tell a forgotten shard from one the setup does without, and a
  deleted shard may not be downloadable again. Check the pairing's note
  (`pair list`), then pass `--allow-partly-paired`. The preview still
  names the pairings. The flag lifts only this refusal: files a pairing
  names or a recipe pins are refused with or without it, and reported
  first. Only files in the record are guarded. After `pull --replace`,
  an old (superseded) copy of the left-out shard is guarded as well, for
  as long as the pairing pins the old copies of the set.
  If only the left-out shard was replaced, the pairing pins no old copy,
  so the old copy of that shard is not guarded; the new one is.

### Removing a produced version

A produced version (see
[admit](#admit--archive-a-model-you-made-with-its-recipe)) changes
only by being removed whole: `remove @NAMESPACE/NAME --version N`
deletes `models/@NAMESPACE/NAME/v<N>/` (record, recipe, configs,
stored aux and license copies, manifest, outputs), then the
`@NAMESPACE/NAME` and `@NAMESPACE` directories if that left them
empty. The preview lists and counts the stored copies, each marked
`(recipe copy)`, with the sizes the recipe pins, so a large stored
calibration set is not deleted uncounted. When the version's record or
recipe cannot be read or is newer than the tool, the preview says so
and reads the file list from disk: the outputs, and every file under
`recipe/auxiliary/` and `recipe/licenses/` as a recipe copy, each with its
size on disk. The preview, the confirmation,
`--yes`, the crash-safe order (record first), and the Ctrl-C re-run
line (which keeps `--version`) are the same as for a hub model.

- An `@` id without `--version`, `--version` on a hub id, a `--version`
  below 1, and `--include` with `--version` are each refused at exit
  2, naming the flag, before the archive is read. File patterns never
  apply inside a version.
- A version that another version's recipe takes an input from is
  refused at exit 2, naming the pinning versions.
- **A paired version is never removed** (spec 0037). A version any
  pairing uses a file of, as primary under the produced id or as a
  companion in a pairing filed under a hub model, is refused at exit
  2, naming each pairing, and nothing is deleted. There is no
  `--force`; the version stays until a later spec adds pairing
  retirement. As for hub files, a `pairing.json` that cannot be read
  or is newer than the tool makes `remove` refuse at exit 1 (fail
  closed). The tool never deletes anything under `pairings/`. This
  check is new in 0.4.0: a 0.3.0 `remove --version` does not check
  pairings and would delete a paired version, so upgrade every host
  that shares the archive before recording the first produced pairing
  (see [Where a pairing lives](#where-a-pairing-lives)).
- A `--version` the id does not have exits 2 and lists the versions it
  does have.
- A version whose own record or recipe is damaged, unreadable, or newer
  is still removable whole; the preview then lists its files from disk.
- Removing the highest version lets the next `admit` reuse its number.
  Every reference to a version also pins its recipe SHA-256, so a reused
  number is never mistaken for the removed version.

Exit codes match the rest of the tool:

| Code | Domain | Cause |
| --- | --- | --- |
| 0 | success | model or files removed; also a declined confirmation ("nothing removed") |
| 1 | archive/usage | path is not an archive; malformed `<owner>/<repo>` or `@NAMESPACE/NAME`; a symlinked model or version directory (refused, never followed); pattern removal against a model with no readable record; a `pairing.json` that cannot be read or is newer than the tool, or a symlinked `pairings/`; a produced version's record or recipe that cannot be read or is newer than the tool (nothing removed) |
| 2 | user input | unknown model (the archive's model ids are listed so a typo self-corrects); a pattern matching nothing; any non-interactive run (no terminal on stdin) without `--yes`; a planned file that a pairing references, or that a produced version's recipe pins; a shard a pairing leaves out of a set it uses, without `--allow-partly-paired`; `--version` misuse (missing for an `@` id, given for a hub id, below 1, or with `--include` or `--allow-partly-paired`); a version the id does not have, one another version's recipe pins, or one a pairing uses (nothing removed) |
| 130 | interrupted | Ctrl-C during deletion — paste the re-run command (printed as the last line) to finish |

Removing whole models, pattern subsets, or whole produced versions is
the only deletion the tool performs; the archive is otherwise
append-only.

## Upgrading hosts that share an archive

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
- **Every 0.7.0 command that changes the archive**, `pull` included, writes
  record schema 8, which says whether a pull took a whole repo
  (`acquisition_scope`). Older hosts read such a hub record and show `newer
  record schema`, but three things go wrong there, so upgrade every host
  first:
  - their `remove` deletes files without clearing a `whole-repo` scope, so
    the record keeps claiming a whole repo;
  - a version 0.7.0 admitted reads as newer and is not checked: `verify`
    exits 1, or 3 when another version uses it as an input;
  - their `admit` skips that version when looking for a match, so repeating
    the admission writes a duplicate version.
- **0.7.1 changes no format**, so hosts upgrade in any order. Until a host
  has it, that host's `remove` still deletes a shard a pairing leaves out
  without saying so. From 0.7.1 a scripted `remove --include ... --yes`
  that would do that exits 2 instead of 0.
- **0.7.2 changes no format**, so hosts upgrade in any order. The line for a
  partial shard set in `verify` and `show` is longer, and `status` can add
  ` (paired)`. A script that matches those lines whole should read `--json`
  instead.
- **0.7.3 changes no format**, so hosts upgrade in any order. Only the words
  for a shard set the tool cannot count differ: `status` says `uncounted` and
  counts the complete sets beside it, and `show` and `verify` give the
  reason. `--json` still says `unrecognized`.

How each version number makes the tool react is in
[`data-structures.md`](data-structures.md#version-numbers-and-how-the-tool-reacts).

## Removed in 0.6.0

Spec 0040 removed the commands that arranged files for a runtime to
serve. The tool archives, records, verifies, and proves that a pairing
loads; whoever builds a runtime (in practice an agent) copies model
files out of the archive or links to them as that engine needs.

- **`views`** (with `--seed-store`, `--tool`, `--dest`, and the
  `LLM_PRESERVER_VIEWS` variable) is gone. A view tree built by an
  earlier release sits outside the archive and holds only symlinks and
  a marker file. Delete it by hand when you no longer serve from it;
  deleting it removes no archive bytes. Nothing refreshes it any
  more, so its links break when archive files move or are removed.
- **`discover --match-ollama`** (with `--search` and `--limit`) is
  gone. To archive a model you run in Ollama, find its hub repo with
  `discover <name>` and pull it. An agent instruction block copied
  from an older [`agents.md`](agents.md) still names this flag;
  copy the block again.
- **`migrate --view-dest`** is gone, along with the preview lines about
  refreshing a view tree.
