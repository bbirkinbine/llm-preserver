# 0000 — llm-preserver (product spec)

**Status:** evergreen
**Last updated:** 2026-12-12

> Distilled from the vault note "Local AI Model Preservation Plan"
> (Obsidian, `Research/AI/`, 2026-07-09). That note is the design
> source; this spec is the actionable product framing. Drafted by an
> agent from that note — Brian to review and revise in place.

## Problem

A model that runs today is not guaranteed to be downloadable
tomorrow: hub repos get renamed, gated behind license/account
requirements, or removed, and a download is only as durable as the
account and network it depends on. Doing this by hand (huggingface-cli invocations, hand-written
records, ad-hoc checksums) is error-prone and doesn't stay current.

A usable preserved model is more than weights: it needs the tokenizer,
config, chat template, license/model card, source URL, checksums, and
a runtime that can load it. Engine repos disappear and force-push past
working commits just as model repos do, and some formats (EXL3, newer
GGUF tensor types) run on exactly one engine, so an archived model
without its engine source can be unusable. The models the user depends
on most may be their own derivatives (quants, merges, fine-tunes),
which no hub holds. `ollama pull` / LM Studio caches are
runtime-locked working copies, not archives.

## Success metrics

- Every archived model a user runs has a **proven pairing**
  (ADR 0004): an engine source commit, the model files it loads, and
  the launch settings, with an offline load test that the tool ran and
  recorded — the archive is *tested*, not just downloaded.
- Each model in the archive carries a complete record: source URL,
  license, format, quantization, SHA256, download date, runtime tested.
- Restoring use of an archived model on a fresh machine requires only
  the archive (weights + metadata + engine source at the pinned commit
  + launch settings), no hub or forge access. Prerequisites (drivers,
  CUDA, system and Python packages) are reinstalled by whoever
  rebuilds — in practice an AI agent — and are not archived (ADR 0004).
- Models the user produces from archived models (quants, merges,
  fine-tunes) enter the archive with a recipe that traces them to
  hub-verified roots (ADR 0006), so the archive stays useful for new
  work if the hubs go away.
- An agent can drive every new command end to end from structured
  output, without parsing prose (ADR 0005).
- A quarterly refresh (add keepers, prune experiments, re-verify
  checksums) takes under an hour of human time.

## Kill criteria

- If maintaining the tool costs more time than the manual
  `huggingface-cli` + checklist workflow it replaces, stop and keep the
  checklist.
- If a mature open-source tool covers the same archive-with-records
  workflow, adopt it and archive this repo.

## Product non-goals

- Not a model *server* or inference frontend — it archives and
  verifies; Ollama/LM Studio/llama.cpp do the running. The one process
  it executes is the bounded offline load test of a pairing
  (ADR 0004). It also never produces models: training, merging, and
  quantizing run outside it (ADR 0006).
- Not a host backup — engine prerequisites, service configuration
  beyond a pairing's launch line, container images, and toolchains are
  out of scope (ADR 0004).
- Not a mirror-everything crawler — models enter the archive by
  explicit user selection, one artifact at a time; no bulk-mirroring
  mode. Backup tiering is a user-assigned label the tool reports on
  (see the tiering report in the roadmap), not a policy it enforces.
  *Revised 2026-07-13:* the original phrasing also banned "discovery,
  search" — the real intent was **no LLM wrapper and no tool
  judgment deciding what to download**. Deterministic discovery is
  in scope: the tool may pass through the hub's own free-text search
  results and typed model-tree metadata (quantized / finetune /
  adapter / merge relations) as facts for the *human* to pick from.
  The invariant that stands: the tool never ranks by its own
  judgment, never selects, and never pulls anything without an
  explicit human pick of an exact repo id. Curated *data* tables
  with pinned provenance (quant-label facts: bits/weight, quality
  tier, common-default marker) are fine; a publisher-reputation
  table ("trust this quantizer") is not — repo download counts are
  the hub's own fact and carry that signal instead.
- Not a redistribution platform — licenses are preserved and respected,
  not circumvented. Gated repos require the user's own accepted terms
  and token.
- No GUI. CLI only.
- No cache or local-file import (*decided 2026-11-05*; the earlier
  roadmap item is withdrawn). Models enter the archive only through
  `pull`, and every file is checked against the hub: downloaded and
  hashed, or, for an unrecorded file already in the model directory,
  adopted only when its SHA256 matches the hub's published hash.
  Importing from Ollama, LM Studio, or Hugging Face caches, or from
  arbitrary local files, is out of scope. Not import: copying between
  archives (`migrate --to`). Tradeoff: a model no longer on the hub cannot be
  archived, so archive what you want to keep while it is still
  published. *Revised 2026-12-10:* one exception — a **produced**
  artifact (the user's own quant, merge, or fine-tune) whose recipe
  names archived inputs by hash and a tool commit preserved in
  `sources/` is admitted under a reserved `@<namespace>/<name>` id
  (ADR 0006). Files with no such recipe stay out.

## Constraints and assumptions

- Solo-maintained, public repo, MIT-licensed, spare-time cadence.
- Python 3.12 + uv; CLI tool.
- Storage is the user's problem (NAS / big disks); the tool must be
  pointed at an archive root and never assume it fits on the boot disk.
- Model sources: Hugging Face Hub first (covers GGUF repos and full
  snapshots). Ollama/LM Studio caches are not sources (see the
  import non-goal above).
- Upstream dependencies: the hub is reached only through
  `huggingface_hub` (HF's official client) and only via the `hub.py`
  seam, so API churn has a one-module blast radius. Engine sources
  (ADR 0004) add `git` (and optionally `git lfs` and the forge's
  release API) as documented external prerequisites. The API is
  stable in practice but carries no compatibility contract:
  client-library drift is caught by Dependabot PRs + CI; server-side
  and metadata drift surface only at runtime (fault domain 4 /
  untrusted-metadata handling) — the live-hub canary in the roadmap
  is the early-warning gap-filler.
- Hardware targets for smoke tests: a consumer CUDA GPU and Apple
  Silicon (Metal/MLX) — but the archive format is runtime-independent.
- The archive layout and record format are decided in ADR 0001
  (`docs/adr/0001-model-storage.md`): a model-first filesystem tree
  (`models/<creator>/<model>/` holding all formats of a model together)
  with a per-model record — a deliberate revision of the vault plan's
  format-first sketch. ADR 0003 made it one directory per source repo;
  ADR 0004 adds `sources/` and `pairings/`; ADR 0006 adds produced
  artifacts under `models/@<namespace>/`. Every structure carries a
  `schema_version` and every cross-link is a pinned reference
  (ADR 0004 rule 12).

## Roadmap pointers

Drafted specs (local-only numbering; a number is consumed only when
a spec file is created, so planned features below carry names, not
numbers):

- `0001-archive-init-and-manifest.md` — **shipped 2026-07-10
  (PR #3)**: archive layout, model-record schema, `init` / `status`
  commands.
- `0002-runtime-views.md` — models are too large to shuttle between
  bulk storage and local disks, so generate disposable symlink/config
  views that let runtimes run models *in place* from the (payload-
  immutable) archive — LM Studio symlink tree, llama.cpp/vLLM direct
  paths, optional best-effort Ollama linker. Phase 1 (Ollama) shipped
  in PR #20; **superseded by `0040-remove-runtime-views.md`**, which
  removed `views` and `discover --match-ollama` (2026-12-17): the
  agent that builds a runtime copies or links files itself.
- `0003-selective-pull.md` — **shipped 2026-07-11 (PR #4)**: `pull`
  downloads selected files from an exact hub repo id with checksums,
  pinned commit, and a schema-v2 record; per-file provenance,
  fault-domain errors, `LLM_PRESERVER_ARCHIVE`, `docs/cli.md`.
- `0004-full-snapshot.md` — **shipped 2026-07-12 (PR #5)**:
  whole-repo-tree download for high-value models (original
  safetensors masters; MLX rides the same path into `mlx/`). Same
  `pull` verb, different *shape*; reuses 0003's machinery. Flag
  later renamed `--all` → `--whole-repo` by 0005.
- `0005-companion-advisory-and-pull-plan.md` — **shipped
  2026-07-13**: archive-aware companion/dependency advisories
  (curated data rules, never auto-add; grouping-mismatch warning),
  `pull --plan` dry run, size confirmation + disk preflight on every
  pull mode.
- `0006-guided-discovery.md` — **shipped 2026-07-13 (PR #7)**: the
  deterministic path from "I only know the model's name" to a
  completed, correctly-grouped pull — hub search passed through
  verbatim → typed model-tree navigation → the existing pull flow.
  Product stance revised alongside it: deterministic discovery is in
  scope; the invariant is no LLM and no tool judgment (see
  non-goals).
- `0007-resume-command-hint.md` — **shipped 2026-07-13 (PR #9)**:
  interactively shaped pulls print the exact direct `pull` command;
  Ctrl-C during any transfer reprints it as the final line.
- `0008-hf-logging.md` — **shipped 2026-07-13 (PR #11)**:
  `--hf-logging` surfaces the HF client's own transfer telemetry
  (stalls, retries, rate limits) on `pull` and `discover`.
- `0009-verify.md` — **shipped 2026-07-13 (PR #12)**: the
  whole-archive drift detector, BagIt-style — *complete* (every
  recorded file exists on disk; catches out-of-band deletion, since
  the tool itself never deletes) and *valid* (every file re-hashes
  to its recorded SHA256; catches bitrot and tampering). Report plus
  exit-code cron contract; repair actions are the user's call. Pull
  deliberately does only a per-file existence check on its own skip
  path (spec 0003) — whole-archive drift detection lives here.

The **live-Hub canary** originally listed here shipped in spec 0022
(PR #40) as a weekly/manual, credential-free compatibility workflow over
the supported client floor and latest 1.x release. It checks public metadata,
discovery, and a pinned 665-byte download while leaving deterministic offline
CI unchanged.

Planned features, spec pending (in rough priority order):

- **Engine sources** (ADR 0004) — `sources/` bare repos kept current,
  with pinned commits that survive upstream force-pushes. Specced as
  `0031-engine-sources.md` (shipped, PR #90).
- **Pairings and the offline load test** (ADR 0004) — which engine
  commit ran which model files with which launch settings, proven by a
  network-denied test. This generalizes the earlier per-model smoke
  test. Pairings shipped as `0033-pairings.md` (PR #93; patches and
  copied files deferred), the load test (`pair test`) as
  `0035-pair-test.md` (PR #95).
- **Produced artifacts** (ADR 0006) — the user's own quants, merges,
  and fine-tunes, admitted with a recipe and versioned. The first half
  (`admit`, `@NAMESPACE/NAME/v<N>` versions) shipped as
  `0036-produced-artifacts.md` (PR #97); pairings and `pair test` on
  produced versions as `0037-pairings-on-produced-versions.md`; stored
  auxiliary inputs and copied input license files as
  `0038-stored-aux-and-license-files.md`. Queued: the lineage walk in
  `show` (0039). `views` for produced versions was dropped when spec
  0040 removed `views`.
- **Agent-first output** (ADR 0005) — `--json` on new commands from
  their first version; existing commands adopt it as queued in
  TODO.md.
- Later: quant-selection UX sugar — the interactive listing should
  annotate recognized quant labels (deterministic lookup table:
  bits/weight, quality tier, "common default" marker) and/or a
  `--quant Q4_K_M` flag as sugar over `--include`; first live use
  produced a Q4_0-instead-of-Q4_K_M mispull (2026-07-11) because the
  labels alone are indistinguishable to a non-expert. *Update
  2026-07-13:* the label table is absorbed into guided discovery
  (above); the companion-file warning half shipped in 0005 as the
  generalized advisory rules. Backup tiering report,
  managed remove/retire (the only sanctioned way to
  delete from the archive — updates record and directory together,
  with confirmation; hand-deletion is what verify exists to catch).
