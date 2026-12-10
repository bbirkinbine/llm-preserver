# Project: llm-preserver

CLI tool that archives local LLMs for long-term offline use.
It pulls model artifacts (GGUF quants, full Hugging Face snapshots)
from model hubs into a runtime-independent local archive, and preserves
everything needed to still run them years later: weights, tokenizer/
config/chat template, license + model card, source URL, SHA256
checksums, a per-model record, and offline smoke tests. Design source:
"Local AI Model Preservation Plan" (Obsidian vault, Research/AI) —
summarized in `docs/specs/0000-product.md`.

Specs use **local-only numbering** (no GitHub issues): next number =
highest existing 4-digit prefix in `docs/specs/` + 1; branches are
`spec-NNNN-<slug>`. See `docs/specs/README.md` → "Local-only mode".

This repo is **public** on GitHub (`github.com/bbirkinbine/llm-preserver`)
or will become public after the first feature lands. Treat every change
as world-readable from commit #1.

An `AGENTS.md` stub sits alongside this file as a portable pointer for
non-Claude agents (Codex, Cursor, Gemini, etc.). `CLAUDE.md` is the
source of truth; `AGENTS.md` points back here.

> **Profiles.** This file ships in every bootstrap profile and describes
> the full workflow surface. Some slash commands and `docs/` files it
> mentions install only under the richer profiles (`--python-core` or
> `--full`); on a thinner install, treat those as "available if enabled"
> rather than guaranteed present.

**Standing rules are split between this file and `.claude/rules/`.**
Rules without a `paths` frontmatter load every session (git workflow,
commit style, public-repo hygiene); path-scoped rules load when matching
files are touched (Python code conventions, agent-legible code,
external-reference provenance). Both carry the same authority as this
file. When the human corrects a recurring mistake, encode the fix in
this file or the relevant rule in the same change — standing
instructions are the error log that compounds.

**Personal preferences stay out of the shared files.** Machine-local or
per-person overrides go in `CLAUDE.local.md` (instructions) and
`.claude/settings.local.json` (settings) — both gitignored by the
scaffold. This file, `.claude/settings.json`, and `.claude/rules/` are
team-shared; don't encode one person's editor, pace, or verbosity
preferences in them.

## Stack

- Python 3.12 (managed by `uv`)
- Planned libs (add via the `dependency-hygiene` skill as features land,
  not up front): `huggingface_hub` (downloads), Pydantic v2 (manifest /
  model-record models), Typer (CLI), stdlib `logging`
- pytest + pytest-asyncio
- ruff (lint + format) + mypy (strict)

## How to run things

- Install: `uv sync`
- Run app: `uv run llm-preserver` (CLI entry point; not implemented yet —
  defined by the first feature spec)
- Run tests: `uv run pytest`
- Lint: `uv run ruff check . && uv run ruff format --check .`
- Type-check: `uv run mypy src/`
- Single test: `uv run pytest path/to/test.py::test_name -xvs`

## Your role: orchestrator

You are the orchestrator for this repo — not only a coder. Your standing
job is to hold the high-level goal (the active spec) and drive the loop,
delegating focused or verbose work to subagents so your own context
stays clean enough to keep that goal in view. Context that fills with
raw test output and file dumps is context that has lost the plot.

Two distinct reasons to delegate — both matter:

- **Independence.** A reviewer that has already seen the implementation
  reasoning is not an independent reviewer. Hand the diff to a fresh
  subagent that has not.
- **Context hygiene.** Verbose work — codebase-wide searches, full test
  output, doc fetches, log scraping — burns the context you need for
  the goal. Push it into a subagent; only the summary returns.

Delegation decision rules — apply these without being asked:

| Situation | Route to |
| --- | --- |
| Task touches > 3 files, or you'd say "go figure out X and report back" | `/plan` — the `planner` subagent |
| About to implement anything past trivial | `/test-first` before any implementation code |
| Implementation done and `/review-check` is green | `/review` (and `/review-adversarial` on meaningful features) |
| Need full pytest output, a wide codebase survey, or doc fetches | A subagent — keep the verbose output out of your own context |
| "Who calls this?" / symbol nav on a *large* repo, with `serena` enabled | The `serena` MCP — query the index, don't grep-storm |
| A change would touch > 5 files | Stop and ask the human first |

**Re-anchor on the spec.** `docs/specs/NNNN-*.md` is the source of truth
for *what* you are building. Re-read the active spec at the start of
each phase, and any time the conversation has drifted from it. If your
context is getting long mid-feature, stop at a phase boundary and
`/clear` — see `WORKFLOW.md` → "Phase handoff".

**Verify before you report.** `/review-check`, the Stop-gate hook when
`--strict-hooks` is enabled, and CI mechanically verify the *code* — but
a claim the gate can't see ("the scrub worked", "these two files are
duplicates", "the service came back up") is only true once you have
proven it. Before you state an outcome,
run the concrete check that confirms it and show the output. "Looks
done" with no command behind it is a guess, and a confident wrong claim
costs more than the check would have.

Scale the loop to the task — heavyweight process on trivial work is its
own failure mode:

| Task size | The loop |
| --- | --- |
| Trivial — rename, typo, ≤ ~10 lines | Branch optional; skip spec and plan; just do it. |
| Small — one function, one file | Branch; spec = one sentence; skip `/plan`; `/test-first` still required. |
| Medium — 3–10 files | Full loop. |
| Large — refactor or new subsystem | Record the cross-cutting technical decision as an ADR (`/adr`) first; full loop; split into medium tasks; do not run it all in one session. |

## Workflow expectations (Spec → Plan → Test-first → Implement → Verify)

The human-facing walkthrough lives in `WORKFLOW.md`; the rendered
diagram is in `docs/workflow-diagram.md`. Honor each phase — don't run
open-ended.

**Autodrive between checkpoints.** When handed a spec to implement,
drive the loop yourself end to end — branch, `/test-first`, implement to
green, `/review-check` — without waiting for a per-phase prompt. Stop
and surface output at exactly two human checkpoints: after `/plan`
(before tests), and after `/review-check` passes (before commit). Never
commit on your own (see `.claude/rules/git-workflow.md`). If
`/test-first` or the gate shows the spec is wrong, stop and raise it
rather than coding around it. This applies to Medium and Large tasks;
Trivial and Small keep the scaled-down loop above.

**Handling review findings.** `/review` and `/review-adversarial` tag
each finding: `[auto-fix]` (mechanical — apply it, re-run
`/review-check`), `[no-op]` (informational), or `[ask-user]` (challenges
a deliberate spec decision or changes product behavior). During
autodrive, resolve `[auto-fix]` findings yourself; an `[ask-user]`
finding is a hard stop — surface it verbatim and wait. The one exception
is an explicit instruction to run unattended ("just ship it"), which is
standing consent to resolve `[ask-user]` findings too.

- **Spec.** Before any non-trivial work, write a short spec under
  `docs/specs/NNNN-<feature>.md` (see `docs/specs/README.md` for the
  numbering, local-only mode, required sections, and
  `## External references` provenance). One paragraph minimum: goal,
  success criteria, non-goals. When the feature has already been discussed
  in-session, `/spec` can draft the body from that discussion (marking any
  assumptions inline); it still stops for the human to review and edit
  before `/plan`.
  On ambiguous features, use `/scope-check` before and `/clarify` after
  the draft if those commands are installed. Product-level direction
  lives in `docs/specs/0000-product.md` (written by the `/product-spec`
  interview, if present); feature specs
  link to it rather than restating product rationale. Cross-cutting
  *technical* decisions — ones costly to reverse that several features
  inherit (storage engine, async/sync boundary, public API shape, auth
  model) — go in an ADR (`/adr`, see `docs/adr/README.md`), not the
  feature spec.
- **Plan.** For tasks that touch > 3 files: `/plan` first. Review the
  plan before any writes happen.
- **Test-first.** Tests come before implementation. `/test-first` writes
  failing pytest tests from the spec; show the failing-test output.
  Only then implement. If installed, `/analyze` after tests cross-checks
  spec ↔ tests coverage before the implementation work starts.
- **Implement.** You must already be on a feature branch (see
  `.claude/rules/git-workflow.md`). Write the minimum code to make the
  tests pass. External-authority values follow
  `.claude/rules/python-code.md` → "External-reference provenance".
- **Usage docs ride the feature.** `docs/cli.md` is the user-facing
  command reference; any branch that adds or changes a CLI command,
  flag, or exit code updates it (and the README quick start when the
  surface changes) in the same change. `--help` stays the generated
  source of truth for syntax; `docs/cli.md` explains behavior
  (idempotency, auth, fault domains) that `--help` can't.
- **Docs sweep before the spec is done** (Brian, 2026-07-12). After
  implementing each spec, sweep every doc the change could have
  touched — `docs/cli.md`, README, `docs/data-structures.md`,
  `WORKFLOW.md`, other `docs/` files, and stale references in
  TODO.md or older docs — updating impacted ones and creating new
  docs when the feature warrants (e.g. a new user-facing surface
  with behavior `--help` can't carry). A grep for the old flag/term
  across `docs/`, `README.md`, and `TODO.md` is the minimum check —
  and grep for the spec number too: creating spec NNNN consumes the
  number at creation, not at merge, so the next-spec pointers
  (TODO.md's "Next spec" header, the CLAUDE.md open-work line)
  update on the same branch (Brian, 2026-07-13).
- **Close-out rides the feature PR — this is mechanically enforced**
  (Brian, 2026-07-13; made a hard gate 2026-08-11 after spec 0017
  broke it). The status-to-shipped flip, the TODO.md **`## Shipped`**
  entry, and the CLAUDE.md session notes go on the feature branch as
  its last commit once the PR is open (the PR number exists from that
  point; "shipped" in a merged PR is self-fulfilling). **Never open a
  follow-up PR for close-out bookkeeping** — spec 0017 did, and wasted
  a review cycle on text that belonged in the PR that was already open.
  `/review-check` now runs `.claude/hooks/closeout-check.sh`, which
  refuses on a `spec-NNNN-` branch while any of those are missing, or
  while `docs/cli.md` is untouched by a diff that changed
  `src/llm_preserver/cli/`. The written rule alone was not enough: it
  existed, said exactly this, and was still skipped.
- **Verify.** Run `/review-check` (ruff lint, ruff format, mypy,
  pytest), then `/review` on the diff; `/review-adversarial` as well on
  meaningful features when installed. Add `/security` and/or
  `/performance` if the opt-in subagent and command are installed and the
  diff trips its triggers. If the product itself contains an LLM/AI
  surface and the `evaluator` subagent plus `/eval` command are installed,
  `/eval` is part of Verify too — it judges output quality a test can't
  assert (`docs/evals.md`). Deterministic projects ship no LLM surface
  and skip it.
- **Bug fixes — confirm the cause before the fix.** Reproduce the
  failure first, then have `/test-first` write a test that fails *for
  the reason you believe is the cause*. A reproducing test that fails
  for a different reason means the diagnosis is wrong — fix the
  diagnosis, not the symptom. Don't commit until that test goes
  red → green.
- **Phase handoff on multi-day features.** Append a `## Phase handoff`
  section to the spec at each phase boundary, then `/clear` and resume
  fresh — see `WORKFLOW.md` → "Phase handoff".
- If a change would touch > 5 files, stop and ask first.

## Code navigation (optional: `serena` MCP)

Default to the built-in tools — `grep` / `glob` / `read`, with a
subagent for wide surveys. **Do not enable `serena` on a fresh or small
repo.** Enable it only once a repo is large or long-lived — when the
agent burns most of its turns re-reading files to rebuild the same
structural map every session. Setup, verification, update, teardown:
`docs/serena-setup.md` (installed with `--full` / `--advanced-docs`).

## Subagents (in `.claude/agents/`)

- `planner` — read-only; produces a plan in markdown.
- `test-first` — writes failing pytest tests from a spec; never writes
  implementation.
- `reviewer` — independent diff reviewer; checks spec match, test
  quality, edge cases, file size, public-repo hygiene.
- `reviewer-adversarial` — same independence, adversarial framing;
  argues against the change. Pair with `reviewer` on meaningful
  features; same output schema for side-by-side reading.
- `security-reviewer` — **enabled** (with the `/security` command): this
  tool talks to model hubs over the network, handles HF auth tokens,
  and consumes untrusted upstream metadata/files. Run `/security` in
  Verify on any diff touching downloads, auth, token handling, archive
  writes, or parsing of hub-supplied data.

Still opt-in (copy from the scaffold's `.claude/agents/optional/`):
`performance-reviewer` (hot paths, DB queries on user-sized data,
async, load) and `evaluator` (only when the *product* contains an
LLM/AI surface — authors and runs evals that judge output quality
against a rubric; see `docs/evals.md`).

## Skills (in `.claude/skills/`)

- `python-module-split` — auto-invoked when a `.py` file approaches 300
  lines; splits a module into a package preserving the public API.
- `python-docstrings` — auto-invoked when a public symbol is added or
  touched; enforces Google-style docstrings.
- `dependency-hygiene` — auto-invoked when `pyproject.toml` adds a dep;
  surfaces maintenance/license/advisory checks before the dep lands.

## Slash commands (in `.claude/commands/`)

Bootstrap profiles decide which commands are installed. `--minimal`
includes only `/spec`, `/plan`, `/test-first`, `/review-check`, and
`/review`; `--python-core` adds the attended workflow helpers;
`--full` adds the optional-reviewer stubs. `docs/project-types.md` maps
each profile to the commands, agents, and skills it ships, and when to
reach for each.

| Command | Purpose |
| --- | --- |
| `/product-spec [name]` | Optional: interview to create/refresh `docs/specs/0000-product.md` (the product-level spec) |
| `/scope-check <desc>` | Optional pre-spec: five forcing questions on ambiguous features |
| `/spec <name>` | Create `docs/specs/NNNN-<slug>.md` scaffold; stops for human edit |
| `/clarify [spec]` | Interrogate a draft spec's underspecified areas; writes answers back in |
| `/adr <title>` | Record an architecture decision at `docs/adr/NNNN-<slug>.md` (independent numbering; for large/cross-cutting technical choices) |
| `/specs-status [filter]` | Refresh the `## Status` dashboard in `docs/specs/README.md` and print the status table in chat |
| `/plan [spec]` | Invoke `planner` on the spec |
| `/test-first [spec]` | Invoke `test-first` |
| `/analyze [spec]` | Read-only consistency check: spec ↔ tests ↔ diff ↔ standing rules |
| `/review-check` | Local quality gate (ruff, format, mypy, pytest); refuses to pass on failure |
| `/review [range]` | Invoke `reviewer` on the diff |
| `/review-adversarial [range]` | Invoke `reviewer-adversarial` on the same diff |
| `/security`, `/performance [range]` | Opt-in reviewers, if installed |
| `/eval [spec]` | Opt-in: author/run the eval suite for an LLM/AI feature, if `evaluator` is installed |

## Hooks and guardrails

Defense in depth, soft to hard — each is one layer, none is a guarantee:

- **Permission deny rules** (`.claude/settings.json` →
  `permissions.deny`) block the Read tool on `.env` / `.env.*` files and
  `*.pem` / `*.key` material. They gate the Read tool only — Bash can
  still print a file, so the behavioral rule in
  `.claude/rules/public-repo-hygiene.md` ("Secrets must not enter the
  context window") is the other half of this layer.
- **Status line** (`statusline.sh`) keeps branch · model · context %
  visible under the prompt every turn — the branch discipline and the
  session-hygiene thresholds (`WORKFLOW.md` → "Session hygiene") both
  lean on it.
- **SessionStart** (`branch-check.sh`) warns when a session opens on
  `main`.
- **PreToolUse** (`block-destructive.sh`) blocks unrecoverable Bash
  commands (`rm -rf /`, `git clean -fd`, `mkfs`, `dd of=/dev/`, …). To
  bypass for a legitimate need, run the command outside the session or
  temporarily disable the hook — do not edit the deny-list for a
  one-off. OS-level sandboxing (`/sandbox`) and permission modes sit
  above this layer; prefer them for unattended runs.
- **PostToolUse** runs `ruff format` after every Edit/Write by default;
  `/review-check` and CI remain the hard gates. If bootstrap was run with
  `--strict-hooks`, this hook also runs `ruff check` + `mypy` after every
  edit. A second PostToolUse hook (`specs-status.sh`) regenerates the
  `## Status` dashboard in `docs/specs/README.md` whenever a spec file
  under `docs/specs/` is created or edited, so the struck-through/live
  status list stays current without a manual step. It only ever rewrites
  its own generated block; the spec `**Status:**` lines remain the source
  of truth.
- **Close-out gate** (`closeout-check.sh`, run by `/review-check`)
  refuses to call a `spec-NNNN-` branch ready while the spec still says
  `draft`, TODO has no `## Shipped` entry, `CLAUDE.md` has no session
  note, or a CLI diff left `docs/cli.md` untouched. Added after spec
  0017 opened and merged a PR with all of that outstanding, then needed
  a second PR to fix it — the standing rule was already written and was
  skipped anyway, which is the argument for a check rather than louder
  prose.
- **PreCompact** injects a reminder to preserve the active spec path,
  branch, and modified-file list through compaction.
- **Stop** (`gate-on-stop.sh`, strict-hooks only) blocks ending a turn
  while `src/` has pending changes and ruff/mypy/pytest are red —
  `/review-check` made mechanical. Note: Claude Code overrides a Stop
  hook after 8 consecutive blocks, so the gate is a strong nudge, not an
  unbounded guarantee; `/goal` and a fresh verification subagent sit
  above it (see `WORKFLOW.md` → "The completion ladder").
- **pre-commit** blocks commits on `main` (`no-commit-to-branch`) and
  scans for secrets (`gitleaks`, `detect-private-key`). A `commit-msg`
  hook (`strip-ai-attribution.sh`) is the mechanical backstop for the
  no-AI-attribution rule in `.claude/rules/commit-style.md`: it strips
  any `Co-Authored-By: Claude` trailer or "Generated with Claude Code"
  footer from the message. `uv run pre-commit install` wires both hook
  types (`default_install_hook_types` in `.pre-commit-config.yaml`).
- **CI** (`.github/workflows/ci.yml`) runs the full gate on every PR —
  the non-skippable backstop. A second `audit` job runs `pip-audit`
  against the locked dependency tree, so a known CVE fails the PR;
  Dependabot (`.github/dependabot.yml`) opens the weekly update PRs that
  fix them. For an unfixable transitive advisory, ignore it explicitly
  with `pip-audit --ignore-vuln GHSA-...` and a comment.

## Beyond a single session

Parallel agents in git worktrees, agent teams, and unattended runs
(`/goal`, `/loop`, `/sandbox` — Claude Code built-ins, not commands in
`.claude/commands/` — and autonomous loops) are covered in
`docs/parallel-agents.md` when the full/advanced docs are installed. The
normal default remains tier 1: one attended session driving the loop;
parallelize only with partitioned file ownership.

## Don't-touch list

- `pyproject.toml` `[tool.uv]` section — ask first
- The model archive itself (wherever `llm-preserver` is pointed at,
  e.g. a NAS path or `~/models/`) — the tool's *output* is irreplaceable
  data; never delete, move, or "clean up" archive contents by hand. The
  one sanctioned deletion path is the `remove` command (spec 0010),
  which keeps the record, files, and staging consistent — the human
  drives it; agents do not `rm` inside an archive. Tests use tmp dirs,
  never a real archive.

## Open work / current state (updated 2026-08-11, end of session 22)

- **Sessions 19–21 left no trace on `main`.** Their work (spec 0016
  implementation, an abandoned spec 0018, and a first draft of spec
  0017 + ADR 0003) lived on branches that were never pushed, in a
  working tree that is gone — this checkout is a fresh clone with a
  single-entry reflog. Treat any session note referring to those
  branches as history, not as recoverable state. The durable
  survivors: spec 0016 and ADR 0002 are merged and on `main`; the
  design conclusion of the lost 0017 work is re-derived from scratch
  in ADR 0003 below.
- **Session 22 (2026-08-11): spec 0017 per-repo model directories
  specced and clarified; ADR 0003 accepted by Brian.** Live-use trigger:
  Brian's friction with a quant repo nesting under its parent
  (`unsloth/...-GGUF` under the meta model). A read-only measurement
  of the live archive decided it — 25 models: the two GGUF
  repos of one model sit in **two different layouts despite declaring
  the same base** (verified against the archived cards; scalar vs.
  single-element-list YAML, which `_first_str` normalizes the same —
  so the split came from a pull-time override the record does not
  keep), and **three directories are named for models the archive does
  not hold** (`Qwen/Qwen3-Coder-Next`, `Qwen/Qwen3.5-122B-A10B`,
  `zai-org/GLM-4.7-Flash` hold only unsloth GGUFs, and `status`
  reports them as archived models). 11 of 25 directories hold a
  foreign `source_repo`: 3 pure renames (138.0 GiB), 8 splits
  (544.5 GiB). Decision: one directory per source repo, lineage moves
  into the record, and a `migrate` command converts in place or into
  a copy at a new root — no re-download, no payload re-hash, because
  paths *inside* an artifact do not change.
  **All six passes are implemented; the archive is converted and
  the gate is green (1064 tests).** `layout.py` owns repo-id → path/URL and the three-way
  invariant; `migrate/` converts in place or into a scoped `--to`
  copy; `pull` lost grouping, `--model`, and
  `require_single_snapshot_source` and gained `--base-model`;
  `status` groups by lineage and `show` reads it both ways.
  `verify.py` and `cli/verify_cmd.py` became packages when the diff
  pushed them past 300 lines; `pull_advisory.py` fell back under the
  cap for free. Review round found two guards that passed with the
  code they named deleted — a remedy assertion satisfied by the
  substring inside *unmigrated*, and the `hub_id` leg of the invariant
  — both now mutation-proved. Two sequencing errors were corrected
  mid-branch, both the same lesson: **the alarm must not precede the
  fix.** `pull --model`'s refusal moved to pass 3 (it would have
  rewritten 57 call sites twice), and the archive-marker bump moved
  from pass 1 to pass 3 (stamping v2 while pulls still wrote v1
  content manufactured the exact state the content gate exists to
  prevent). `/clarify` settled five
  calls: `migrate --to` takes `--repo` for a cheap scoped rehearsal
  (hardlinking rejected); a v1 archive must convert before `pull` /
  `remove` will write to it (exit 2) while `verify` says `unmigrated`
  at exit 1 and the schema marker flips only after a *full* migration —
  which is what keeps the duplicate-target case at the zero it measures
  today; `status` groups by lineage with an unarchived base shown as a
  `not archived` header; `--model` becomes `--repo` on `verify`
  with the old name as an alias (`remove`'s id is a positional, so it
  has no flag to rename — `/test-first` caught that); empty owner dirs go by
  `os.rmdir`, never `rmtree`. **Merged as PR #27**, CI green. Thirteen
  defects surfaced: **seven from live use** (nested directory removals;
  EPERM moving payload whose ADR 0001 lock returns as the BSD immutable
  flag over SMB, and the same bug pre-existing in `remove`, which
  deletes the record first; a record understating its own schema after
  a merge; `--role`/`--base-model` silently discarded on a no-op pull;
  a `discover` frame overrun; and verify rewriting a stale manifest in
  silence), **six from the review round** (a manifest committing to
  bytes `save_record` then changed; a resumed migration double-recording;
  a rename dropping record fields; `status` listing a model twice in a
  lineage chain; an unusable card `base_model` crashing a pull after the
  payload landed; criterion 24's marker flip never implemented). The
  reviewers' shared diagnosis is the durable lesson: `migrate` kept
  meeting problems the *planner* could already see, after payload had
  moved — those checks now live in `migrate/guards.py`. Two CI-only
  failures taught the platform rule now in
  `.claude/rules/python-code.md`: mypy checks against the platform it
  runs on, and `skipif(chflags)` tests never run on Linux CI at all.

- **Session 18 (2026-08-06, medium-tier, PR #25): spec 0015 discover
  paging windows + stable pick numbers shipped.** Live-use trigger:
  a `mistral 7b instruct 0.2` tree frame scrolled off the top with no
  way back under `screen`. That was the visible half; the review of
  the paging code found the real defect — `_tree_stage` kept children
  in a flat list **re-sorted by relation every loop**, so a newly
  fetched quantized page was inserted ahead of finetune rows already
  numbered on screen: measured, **60 of 80 pick numbers named a
  different repo after one `m`**, silently (read a number, press `m`,
  type it, land somewhere else). The existing regression test could
  not catch it — single relation, where the re-sort is a no-op. Fix:
  rows numbered once on arrival (`RowSequence`, never re-sorted), one
  terminal-sized window per frame (`WindowCursor` + `fit_rows`), `b`
  steps back a page with no network call, fetching decoupled from
  display (one page feeds several windows; buffer tops up *before* a
  window underfills, or the tail of a batch becomes a runt one-row
  frame — measured 19,1,19,1 at 80x24). 0006 fetch granularity
  untouched: one page per relation, all four advanced together.
  Hard-won facts: **`shutil.get_terminal_size` reads `LINES`/`COLUMNS`
  before asking the OS — verified live, `LINES=99` changes its answer
  even under a pipe** — so the `isatty` gate must come first or an
  exported `LINES` on CI changes piped output and breaks determinism.
  **Window sizing must count physical lines, not logical ones**: real
  hub ids render 90-100 chars and wrap at 80 columns, so a
  logical-line budget promised one screen and delivered 39-45 physical
  rows on a 24-line terminal — the exact failure the spec existed to
  fix, reintroduced. `tree_chrome_lines` charges the chrome the same
  way, including the `your path:` breadcrumb, which nothing bounds the
  way `MAX_PARENT_HOPS` bounds the ladder (six hops = 444 chars).
  `CliRunner` swaps `sys.stdout` after any patch of it, so a TTY must
  be simulated at the resolver seam, not by faking `isatty`. Review
  round earned its keep AGAIN — three reviewers converged on the same
  three defects, two measured identically and independently: the
  footer counted rows *fetched* while the prompt accepted only rows
  *displayed* (advertised `of 80`, refused `60`); runt frames; and
  `resolve_window_size` tracebacking on a detached/closed stdout
  (0011/0012 class, worse than usual because it ran *before* any
  output, turning a silent no-output run into a crash). `flow.py`
  split into flow/stages/prompts/window. 857 tests. **Deferred: the
  live run inside `screen` on a real terminal — sizing is simulated in
  tests, and every live-use round here has out-found the review round
  on usability.** Queued from this session: artifact classification /
  lineage requirements (`requires_base`, `archive_policy`) so the tool
  can say "archived but will not run" before the download.

## Earlier sessions (updated 2026-07-31, end of session 16)

- **Session 16 (2026-07-31, small/medium-tier, PR #23): spec 0014
  skip-confirmations-on-nothing-to-do shipped.** Live-use trigger
  opened the session: re-pulling `gpustack/bge-m3-GGUF` asked the
  canonical-model y/N, then revealed everything was already archived.
  Fix: `prepare_pull` resolves the home tentatively, plans first, and
  asks the grouping/every-weight questions only when the plan has
  work (`to_download or adopted` — adopt-only still prompts: the
  answer decides where the record lands); the no-op path prints the
  same INFO lines, a new honest final line ("is already archived
  in ...; nothing new to pull" via an `on_no_op` seam mirroring
  `on_transfer_start`), and exits 0 — non-interactive complete
  re-pulls flip 2→0, so scripted re-pulls are idempotent. The review
  round (reviewer + adversarial + security, PoC-driven) earned its
  keep AGAIN: a hostile `base_model` plus a name+size-matched
  hashless file could steer a silent exit-0 "already archived"
  verdict at another model's directory — so the prompt skip is scoped
  to *user-chosen* homes (typed repo id or `--model`), and a
  hub-derived home (declared base_model) confirms before naming any
  directory, upholding the 0006 invariant verbatim. Riders:
  adapter-config advisory fetch now requires a hub-declared size
  (reachable with zero prompts); `pull_grouping` split into
  propose/confirm/parse; `pull_metadata.py` split off (300-line cap);
  dead `resolve_model_id` deleted. Hard-won facts: `--plan`'s
  would-ask lines must mirror the real pull exactly (absent for a
  no-op user-chosen home, present for hub-derived — both pinned);
  red→green was proven against a throwaway main worktree, not
  assumed. Queued: planning hard stops should name the model
  directory (they can now fire before any prompt puts the home on
  screen). Deferred: live re-run of the bge-m3 no-op on the real
  archive. 754 tests.

- **Session 15 (2026-07-31, medium-tier, PR #22): spec 0013 Ollama
  match shipped.** `discover --match-ollama <name[:tag]>`: local
  manifest digest (read-only; fixed-order store probe — $OLLAMA_MODELS
  sole candidate when set, else user-local, else Linux system root —
  disclosed in output) matched against per-file LFS SHA256s the seam's
  `RepoFile.sha256` already carried (no seam extension needed);
  verdicts byte-identical/unverified-with-size in hub order; matches
  in a footer whose last line is the pasteable `pull --include`
  command plus hub facts (shared `summary_facts` renderer) for
  provenance picking among identical bytes. `--search` overrides the
  term, `--limit` (max 500) pages deeper. Phase B (0011 deferral):
  `PullInvalidIdError` + `ollama_shape_hint` append the recovery
  command to pull's invalid-id error; alphabet-gated tokens only.
  Store layout constants extracted to `ollama_layout.py` (shared with
  views); `discover_cmd.py` → package (command/flow). Review round
  (reviewer + adversarial + security, PoC-driven) earned its keep:
  fnmatch-breaking filenames made the pasteable command archive
  nothing (glob.escape + suppress-on-scrub-change), `/` and `..` in
  name components reached manifest paths (alphabet gate at parse),
  RecursionError traceback on hostile manifest JSON (0011/0012
  class), leading-dash tokens in hint text. FOUR live-use
  adjudications from Brian's real bge-m3 runs: pasteable command was
  buried in a wall of text (no-GGUF roll-up + command-as-final-line
  footer); roll-up itself became a 440-name wall at --limit 500
  (truncate at 10 + count); multi-match footer must say "run any ONE"
  (six matches are the same bytes); Linux system installs must work
  out of the box (the store probe). Hard-won facts: matcher
  live-verified twice (1 match at depth 20, 6 at 500 — the tool
  out-found the by-hand run); one byte-identical hit suffices, so the
  500 ceiling holds (zero-match depth is --search's job); earlier the
  same session, PR #21 (rebase-merged) added the hybrid pointer to
  the print-only views output. Deferred: real-store manifest as a
  checked-in fixture (only the human can capture it); phase B hint
  not yet eyeballed live (tests cover it). 736 tests.

- **Session 14 (2026-07-30/31, medium-tier, PR #20): spec 0002 phase 1
  (runtime views, Ollama) shipped.** The `views` command: record-driven
  eligibility scan (GGUF + recorded sha256; per-artifact skip roll-up so
  a 32-file snapshot is one reasoned line), marker-owned disposable dest,
  and an Ollama adapter that seeds an external store with blob symlinks
  plus **tool-synthesized manifests/config blobs**. The drafted
  seed-and-delegate design (seed blobs, let `ollama create` write the
  paperwork) **failed its own gating live test** — the adversarial
  reviewer ran it: ollama 0.32.0 `create` marks GGUF layers
  `rewriteForCreate` and rewrites them into a new full-size blob under a
  new digest, so delegation always copies (seeding merely halves it).
  The spec's named fallback was implemented the same night and
  live-verified end to end: a `schemaVersion: 2` manifest (mirrored from
  a real store) + minimal config (`model_format`/`rootfs.diff_ids`) over
  the symlinked blob lists AND serves — real embeddings through the
  seeded link, 12 KB store over a 1.15 GB model, via the real CLI.
  Hard-won facts: blob digest = SHA256 of file bytes, so recorded
  digests are blob names for free; no template/params layers synthesized
  and none needed — chat fidelity closed by the human live test
  (Ollama falls back to the GGUF's embedded template); Ollama PR
  #15735 ("manifest-v2") would move the manifest
  tree — layout constants carry provenance comments. Review round
  (reviewer + adversarial + security, all PoC-driven) earned its keep:
  forged/foreign marker → rmtree rights (marker content now validated,
  archive-root match required), marker-symlink wrote INTO the archive
  (mkstemp+replace now), lexical prune containment fooled by `..`,
  relative archive path → dangling links, unsanitized dir names reaching
  paste-able commands (0007 class; ids validated via ID_COMPONENT_RE,
  everything quoted+scrubbed), degraded-dest tracebacks (0011/0012
  class). Unattended overnight run under standing consent ("complete the
  loop"); remaining human step: live check on the real archive + real
  Ollama, then merge. 636 tests.

- **Specs 0001, 0003, 0004, 0005, 0006, 0007, 0008, and 0009 are all
  merged.** The loop is live-verified end to end: discover (name →
  tree → pull) or pull by exact id → advisories/--plan →
  status/show → verify, with a printed resume command surviving any
  interrupted transfer.
- **Session 9 (2026-07-13, medium-tier, PR #11): spec 0008
  `--hf-logging`.** Vendor-telemetry passthrough on pull/discover:
  `RUST_LOG=info` set at command startup only when unset (an
  inherited filter wins, with one notice line naming it — an
  accidentally empty `RUST_LOG` must not read as a broken flag),
  `huggingface_hub` raised to exactly info via its typed
  `set_verbosity`; debug (cURL/request URLs) unreachable by any flag
  combination; no self-identification to the hub. Three checkpoint
  adjudications: the override notice; the 0007 resume hint replays
  `--hf-logging` (not `--verbose` — the hint serves the
  stalled-transfer scenario the flag exists for); one activation
  line because healthy transfers are provably silent at info (a
  control run with `RUST_LOG=info` exported externally was equally
  silent). Hard-won facts: `hf_xet` imports lazily inside the
  download path — a tripwire test pins it, since an eager import at
  startup would run the Rust env read before the flag's write; an
  invalid `RUST_LOG` kills `uv run` itself before Python starts (uv
  is a Rust binary reading the same variable; installed entry points
  are unaffected); tracing tolerates invalid filters silently; Xet
  console lines go to stdout (vendor default, no `with_writer`)
  while tool and Python client diagnostics go to stderr. Live
  hygiene sweep of flag-on output: clean (recorded in the spec).
  Stall-time rendering is the one deferred criterion — the first
  real stall (or a mid-transfer wifi toggle) closes it. 455 tests.
- **Session 8 (2026-07-13, small-tier, PR #9): spec 0007
  resume-command hint.** Interactively shaped pulls print the exact
  direct `pull` command (absolute path, quoted patterns, confirmed
  grouping as `--model`) after the confirms; Ctrl-C during any
  transfer reprints it as the final line, exit 130. Two live-use
  adjudications: (1) the Ctrl-C print is unconditional — a resumed
  (user-typed) pull's interrupt printing nothing read as a miss;
  (2) shell-history injection is impossible (child processes cannot
  touch the parent shell's history), so the interrupt-time final-line
  print is the deliberate substitute. Security review added
  `looks_like_repo_id` validation at hint composition (quoting cannot
  defuse an argv token — a hub id like `--yes` must not become a
  flag on paste) and sanitize-before-quote. Queued in TODO: extend
  `clean_text` to bidi/zero-width chars (Low/theoretical).
  `pull_exec.py` → `pull_exec/` package (plumbing/prompts/flow).
  README documents `uv tool install --editable .` — the hint assumes
  the CLI is on PATH, and `uv run` only works from the project dir.
  436 tests.
- **Session 7 (2026-07-13, trivial-tier, PR #8):** `-h` now works as
  a help alias on every command (`help_option_names` on the root
  Typer app propagates to subcommands); the Typer-provided
  `--install-completion` / `--show-completion` flags were kept and
  documented in `docs/cli.md`. Second CI-only rich-ANSI test failure
  became a standing rule: `.claude/rules/python-code.md` → "Asserting
  on CLI output in tests" (`click.unstyle()` + the FORCE_COLOR repro
  recipe). 419 tests.
- **Spec 0006 shipped 2026-07-13 (PR #7, rebase-merge, four
  commits):** the `discover` command — hub search verbatim (relevance
  order stated on screen) → model-tree navigation (ancestry ladder
  root-at-top, your-path breadcrumb with stack-pop, stable `0` pull
  key, `m` pages every relation, frame-separator rules, archive-mode
  choice pick-files vs whole-repo) → the unmodified pull flow via the
  extracted `cli/pull_exec` core with `model=None` (pull's
  confirm-gated grouping decides the home — the review round's
  unanimous finding: hub metadata must never name an archive
  directory without a human yes). Hub seam grew search_models /
  list_children / model_summary; `hub.py` split into the `hub/`
  package. 417 tests. FIFTEEN live-use adjudications from Brian's
  manual testing shaped the UX — the manual-verify loop out-found
  the review round on usability; budget real time for it.
- Hard-won facts from 0006: the hub's model-tree index (`baseModels`
  expand) is *rename-resolved* by the hub while card `base_model`
  goes stale — two sources, different freshness; pulls now
  rename-resolve the declared base with one disclosed light call
  (second sanctioned exception to one-metadata-call, after the
  adapter-config fetch). The 0000 non-goal was revised (2026-07-13):
  deterministic discovery is in scope — the invariant is no LLM and
  no tool judgment, not "no search". Pre-commit hooks choke on mixed
  staged/unstaged state (ruff autofix conflicts on stash restore) —
  commit with `git stash push --keep-index --include-untracked`,
  which also proves each commit green in isolation.
- **Session 10 (2026-07-13, medium-tier, PR #12): spec 0009 verify
  shipped.** The whole-archive fixity audit: complete vs valid,
  existence → size → hash fail-fast, `--quick`, `--model` scoping
  (an option, not a positional — two optional positionals with the
  env-var fallback are unparseable), exit codes 0/1/2/5/130 with
  unhashed/unrecorded informational. Review round paid off: security
  PoC-confirmed two symlink exploits (recorded paths followed out of
  tree; a planted sidecar-`.tmp` symlink redirecting the manifest
  write — now mkstemp O_EXCL), adversarial reproduced a crash on
  read-only model dirs (now a per-model "manifest not refreshed"
  warning, audit continues, exit unchanged). Hard-won facts: the
  manifest's record line must hash the *on-disk* record bytes — a
  loaded record's re-serialization is not byte-identical, and
  `sha256sum -c` would reject the sidecar verify itself wrote; Click
  usage errors exit 2, so exit 2 is the whole user-input domain, not
  just "unknown --model"; a model whose record carries no hashes
  reports `complete`, never `valid`. Live-use adjudication mid-PR:
  result-lines-only progress left Brian "staring at nothing" during
  large hashes — TTY runs now get a checking line per model and an
  in-place byte counter (0.5s throttle); non-TTY output stays
  byte-identical (the hash seam gained a `progress` kwarg; fakes
  must accept it). 509 tests.
- **Session 11 (2026-07-15, medium-tier, PR #14): spec 0010 managed
  remove shipped.** The `remove` command — whole-model and
  `--include` pattern-scoped deletion, the one sanctioned delete path
  (record + files + `.staging` kept consistent). Preview-then-confirm;
  `--yes` skips the question, not the disclosure; a non-interactive
  run without `--yes` refuses (exit 2) rather than act on a piped
  answer (Brian's tightening call at the review checkpoint); crash-safe
  by deleting the source of truth first; Ctrl-C reprints the re-run
  command. Two queued chores landed first as their own commit:
  `records.py` → `records/` package, and the tool-owned-filename
  reservation in `FileEntry.path`. Shared helpers extracted for reuse:
  `model_scan.unrecorded_files`, `cli/model_errors` (id validation +
  unknown-model listing). The review round paid off hard: security +
  adversarial + a self-audit PoC-confirmed **three symlink-escape
  vectors** on a copied archive (recorded path through a symlinked
  intermediate dir; a symlinked *creator* dir, which the leaf-only
  `is_symlink()` check missed and `rmtree` would have followed out of
  tree; a symlinked `MODEL-RECORD.md` that `save_record`'s plain
  `write_text` wrote through) — all now refused/contained with
  regression tests, matching verify's 0009 `resolve()`/`is_relative_to`
  posture. Adversarial also caught a pattern-mode record/disk mismatch
  on a symlinked recorded payload (silently de-listed but not deleted,
  un-convergeable — now refused) and a read-only-dir traceback (now a
  clean error). Hard-won facts: typer bundles its own click
  (`typer._click`), so `typer.confirm` raises `typer.Abort` (not
  `click.Abort`) and the test runner's streams are
  `typer.testing._NamedTextIOWrapper` (patch that class, not click's,
  to simulate a TTY); `rglob`/`rmtree` on 3.12 do not descend
  symlinked dirs (the escape vector is record-derived paths, not the
  sweep). `remove.py` split into a `remove/` package
  (models/plan/execute). 562 tests. Deferred to smaller items:
  artifact/`--format` pruning, retire/tombstone mode.
- **Session 12 (2026-07-15, small-tier, PR #15): spec 0011 clean
  error on an invalid repo id shipped.** A bad Hugging Face repo id —
  the live-use trigger was an Ollama `name:tag`
  (`pull 'qwen3-vl:30b-a3b-instruct'`) pasted where a hub
  `<org>/<name>` id is expected — crashed with a rich Traceback.
  Root cause: `huggingface_hub`'s `HFValidationError` subclasses
  `ValueError`, which the hub seam's `MAPPED_EXCEPTIONS` tuple did not
  include, so it escaped `map_hub_exception` unmapped. Fix is one
  branch mapping it to `PullUserError` (exit 2) plus the tuple
  addition; the existing CLI `PullUserError` → exit-2 path carried the
  clean message with no new plumbing. The validity verdict is deferred
  to the library's own validator, so no valid id is over-rejected
  (a hand-rolled pre-flight check was explicitly deferred to avoid a
  second validator diverging from the hub's rules). Hard-won facts:
  the CLI end-to-end test must drive the **real** `HubClient`, not the
  `FakeHubClient` seam — the fix lives inside the client's
  `except MAPPED_EXCEPTIONS → map_hub_exception` path, so a fake would
  bypass exactly the code under test; it stays hermetic because
  `validate_repo_id` rejects the id locally before any HTTP request
  (`HF_HUB_OFFLINE=1` set as a belt). The new test pushed
  `test_cli_pull.py` past the 300-line cap, so the error /
  fault-domain / output-hygiene tests were split into
  `test_cli_pull_errors.py`. Both reviewers returned ship; the one
  security item (bidi / zero-width chars surviving `clean_text`) is
  pre-existing and already queued from spec 0007, covered for free
  when that scrubber hardening lands. Ollama-shape detection in the
  message was deferred. 567 tests.
- **Session 13 (2026-07-19, small/medium-tier, PR #18): spec 0012
  staging-leftover detection shipped.** Live-use trigger opened the
  session: "we ran verify and everything verified even though I
  believe I have partially downloaded models that didn't finish." Root
  cause: an interrupted pull leaves partial bytes in
  `.staging/<creator>/<model>/` and writes no record (record is written
  last, after the batch move into `models/`), and `.staging/` is a
  sibling of `models/` that neither `verify` nor `status` walks — so a
  record-based audit is structurally blind to it. Fix: a hash-free
  `staging_leftovers()` scan in `model_scan.py` (beside
  `unrecorded_files`), exposed as `verify --staging` (deep view, skips
  the audit) plus an informational footer on plain/`--quick` verify;
  detection only, read-only, resolution via existing `pull` (resume,
  staging reused) / `remove` (discard — already handles staging-only).
  Two checkpoint adjudications: **count the whole leaf, hf `.cache/`
  bookkeeping included** — the goal is to surface all incidental space
  a verify can't see and let the human decide, not classify payload vs
  hf-internal (which would depend on hf's cache layout and hide a single
  large file interrupted mid-download, whose bytes live only in
  `.cache/…/*.incomplete`); and the `--staging` `--model` id namespace
  is the staging tree, not `models/`. Adversarial review earned its
  keep: the footer and the `--staging` scan both tracebacked on an
  unreadable `.staging/` (chmod-000 / NFS `ESTALE` / foreign-uid copy) —
  the exact 0011-class regression — now a clean exit / skipped footer,
  regression-tested. Hard-won facts: hf downloads via
  `hf_hub_download(local_dir=staging_dir)`, which leaves
  `.cache/huggingface/` bookkeeping in the leaf, so a real interrupted
  pull's "N partial files" count includes hf metadata sidecars (tiny) —
  the size, not the count, is the load-bearing signal. Live-verified on
  the real archive: `verify --staging` surfaced four genuinely abandoned
  pulls (Qwen3-Coder-Next, Qwen3-VL-32B-Instruct, Devstral-Small-2507,
  gpt-oss-20b), all cross-checked absent from `status` (11 archived
  models, none matching) — small sizes (KB–MB) meaning each was
  interrupted early, before any weight shard landed. `test_cli_verify`
  split further: `--staging` deep view vs `test_cli_verify_footer.py`
  for the footer, both under the 300-line cap. 595 tests.
- **Spec 0016 specced and planned 2026-08-06, not yet implemented.**
  ADR 0002 **accepted**; spec `draft` with its phase-1 plan and every
  design question resolved inline (see its `## Implementation plan`).
  `artifact_type` is `adapter | quant | full-weights | unknown` —
  collapsed from five because `merged` is a claim about history no
  file proves (mergekit writes only a README model card) and
  `full-checkpoint` vs `base` is lineage, not artifact type.
  Stored: `artifact_type` + evidence, `base_model`, `parent_models`.
  Derived at read time, never stored: needs-a-base, base-satisfied,
  derivable — storing them is a staleness bug, since each is a
  function of state that changes after the write. **Split into two
  PRs by decision 2026-08-06:** docs + ADR + spec land first (they
  document behavior that already exists), then implementation runs as
  four checkpointed passes on its own branch. Hard-won from planning:
  classification must be written inside `update_record` *before*
  `write_manifest`, or the manifest's anticipated record hash is wrong
  and `verify` calls the record invalid forever; and `pull_advisory.py`
  is already 304 lines, over the cap, which pass 3's shared
  archive-walk extraction happens to fix.
- **Session 23 (2026-08-12): spec 0018 pull file listing window
  shipped, PR #31.** Live trigger: `discover 'kimi k3'` →
  `unsloth/Kimi-K3-GGUF` → `1 = pick files` printed **171 file rows
  into a 24-line terminal**, one stage after discover's own windowed
  frames — spec 0015 had fixed that stage and named this listing out
  of scope in its own non-goals. Windowing alone would have been the
  wrong fix: this stage prompts for a *glob*, and what decides the
  glob is which quant directories exist, not the 166 shard names, so
  paging it costs nine keypresses to learn what a roll-up says in one
  frame. Shape: overflow on a TTY opens on a **directory roll-up**
  (171 rows → 14), every file one `f` away, `m`/`b` paging, `s` back
  to the roll-up keeping your place; piped runs and repos that fit are
  byte-identical to before, which is what kept every existing pull
  test valid unchanged. Carried by two neutral refactors —
  `cli/discover_cmd/window.py` → `cli/window.py` with `is_interactive`
  public (the pull flow needs the *verdict*, not a size derived from
  it: `resolve_window_size` answers a 20-line window for a pipe, right
  for discover and wrong here), and a neutral `text_window.py` owning
  the one physical-line rule (`wrapped_height` + new `fit_by_cost`,
  `fit_rows` as its adapter). **The plan round earned its keep before
  a line was written**: the spec claimed it would reuse `fit_rows` and
  `row_line_cost`, and neither is callable from here — `fit_rows`
  reads a relation off a `NumberedRow`, `row_line_cost` renders
  `  {n}. {repo_id}` — so "reuse" had to become "extract". **The
  review round found the headline criterion failing in a width band
  nobody looked at**: the frame was sized against `footer_line(1, …)`,
  the *narrowest* first index, so at 42-43 columns the real footer
  wrapped and frames rendered 25 physical rows on a 24-row screen —
  found and measured identically by both reviewers, and invisible to
  the test written to pin that very criterion because it was hardwired
  to `COLUMNS = 80`. **Six further load-bearing guards survived
  deletion with all 46 tests green** (the `b` history stack, the
  `and back` / `and more` / `and offer_rollup` gates, the prompt's
  chrome charge, key matching on the expanded frame) — the spec 0017
  lesson repeating, all now mutation-proved by a 141-case geometry
  sweep over widths 30-120 and heights 14-60. Durable rules learned:
  **charge chrome at its widest *form*, not merely its widest line** —
  a footer whose numbers grow as you page is a different width later
  than at frame one; and **a frame-sizing test pinned to one terminal
  width cannot fail**, so sweep the geometry. **Four product calls went
  to Brian and all four changed the product**, each an instance of the
  same rule — *a frame that teaches something must not punish the human
  for acting on it*: a reserved key that does nothing on this frame now
  re-prompts instead of falling through as a glob (`m` on the last page
  cost a 210-row no-match error, a bigger wall than the one removed);
  that no-match error now samples ten paths and counts the rest (spec
  0013's shape, and it meant reaching into `selection.py`, which this
  spec's non-goals excluded — taken anyway because the roll-up is what
  makes the error reachable); the roll-up's prompt names one of the
  repo's own directories, since the frame puts those names on screen
  and typing one un-globbed matches nothing; and a directory total that
  is a floor is marked `+`. 1297 tests. Declined and queued:
  type-to-filter, a match-preview loop. Found and deliberately left:
  EOF at this prompt exits 1 rather than 2 (pre-existing, in TODO), and
  below 48 columns the roll-up is withheld so a narrow pane degrades to
  paging.
- **Session 24 (2026-08-12/13, PR #33): spec 0019 pull staging
  cleanup.** Live trigger: `verify --staging` reported
  `Qwen/Qwen3-Coder-Next  2.4 KiB,
  42 partial files` for a model that was fully archived — Brian's
  question was "is this orphaned staging from my code changes?" It was
  not. Zero payload bytes: 21 zero-byte `.lock` files and 21 ~124-byte
  `.metadata` sidecars, hf's own bookkeeping. The real defect was one
  the report only pointed at: `shutil.rmtree(prep.staging_dir)` sat
  **inside** the same `try` whose `except OSError` raises
  `PullEnvError` (exit 3), and ran *after* `write_manifest` and
  `save_record` — so a cleanup that could not finish reported failure
  over a complete, hashed, recorded 160 GiB pull. **The cause was
  confirmed from evidence, never inferred**, and that is the reusable
  part: the installed CLI is an *editable* install of this tree
  (`llm_preserver.pth`), so the code that ran is the code on disk;
  `MODEL-RECORD.md` at 04:58 proved execution reached the `if`; 40
  shards proved `to_download` was non-empty. Then the host's unified
  log supplied the mechanism — `DarkWake from Deep Idle` at 04:42,
  two SMB reconnects, and `Could not reopen durable handle for
  model-00026-of-00040.safetensors.lock`, **the exact file the residue
  starts at**. A scratch-dir repro on the live share closed it: plain
  `rmtree` 10/10 clean, `rmtree` with one open fd → `ENOTEMPTY` (macOS
  smbfs renames a still-open file rather than unlinking, so the parent
  `rmdir` sees a non-empty dir). Brian's own guess (network failure)
  and the fd hypothesis were the same event. Fix: cleanup moves
  outside the try — one WARNING naming leaf + errno and saying the
  archive is *complete*, exit 0. New `staging_cleanup.py` is where
  *pull* deletes inside `.staging/`; `model_scan.py` stays read-only.
  **The review round cut half the spec, and that is the durable
  lesson.** The draft had the 0014 no-op path clear a leaf holding
  only `.cache/` bookkeeping, making residue self-healing. The
  adversarial reviewer reproduced the kill: **huggingface_hub writes
  its `.cache/huggingface/` scaffolding before its first network
  call**, so a *running* pull's leaf is byte-indistinguishable from
  dead residue, and a second terminal's re-pull deleted the live leaf
  and killed the first pull with the very exit 3 the spec removes —
  a harm `main` does not have, invited by the tool's own warning text
  ("a later pull will clear it"). Compounding: a hub repo can ship its
  own `.cache/` dir (the tool archives `gguf/.cache/params.json`); the
  `.incomplete` guard is largely vestigial in hf 1.24.0 (partials
  unlink in a `finally`, no resume); and recovery needed the hub, so
  an offline re-pull could not clear an already-archived repo. **A
  convenience that introduces a new delete must clear a much higher
  bar than the bug it rides with** — the exit-code fix was unbreakable,
  every finding lived in the guard, and deleting the guard deleted the
  findings. Cutting it also removed the only two external-authority
  constants, so nothing shipped depends on hf's local-dir layout.
  Residue now waits for a human, and the warning and docs say so.
  1327 tests. Hard-won: `pull.py` at 294 lines, so the next change
  there should split it; `Path.rglob` silently swallows per-directory
  `OSError`, so an unreadable subtree reads as *empty*, not as an
  error — any future "is this safe to delete?" walk must use
  `os.walk(onerror=...)`. Queued: `verify --staging --clean`, and a
  pre-existing bug both reviewers found — a successful `--include`
  pull deletes another subset's parked staged bytes, identical on
  `main`, left out to keep this diff one idea.
- **Session 25 (2026-08-16): spec 0020 planning-stop recovery
  command.** Live trigger: a `discover 'deepseek v4 flash'` walk —
  search, tree, `0` to pull, `1 = pick files`, patterns
  `*dspark*,*UD-Q4*,*UD-Q8*` — ended on "re-run with `--refresh-docs`"
  and Brian's question was "re-run *what*?" `--refresh-docs` is a
  `pull` flag; `discover` does not have it, shell history holds only
  the `discover` invocation, and the pull's shape existed nowhere but
  scrollback. **The cause was confirmed from the record, not
  inferred**: `show` proved the repo was already archived on
  2026-08-05 at commit 57326b9 (UD-Q4_K_XL ×5, UD-IQ1_M ×3), that
  docs ride along on *every* pull regardless of `--include`
  (`selection.py:106`, spec 0003), and that unsloth had edited the
  README upstream (recorded 5651 bytes, hub now 5826). The record's
  own `verified` vs `hashed-locally` split corroborated why size was
  the only comparison available: README is a plain git file, so the
  hub publishes no SHA256 for it. Nothing was broken — an upstream
  edit caught by design, on a file the human never selected. The
  defect was that the stop is a dead end: it raises inside
  `prepare_pull`, and `compose_resume_hint` is wired to `pull_model`'s
  `on_transfer_start` seam, one step later — so the one code path that
  would have handed over a command never runs. Fix:
  `PullDocRefreshError(PullIntegrityError)` as a typed carrier (the
  `PullInvalidIdError`/spec 0013 precedent), `_compose_pull_command`
  extracted so `compose_doc_refresh_hint` reuses the scrub-then-quote
  path rather than copying it, and one `isinstance` branch in the
  handler. **The carrier carries nothing but its type** — the flow
  already holds the shape that reproduces the pull, and a
  payload-carrying exception would be a second copy of it. `patterns`
  moved above the `try` so the handler reads a provably bound name.
  Absorbs the queued "planning errors should name the model directory"
  item (queued from the 0014 review round). Deliberately unlike the
  0007 hint, the line
  prints on **every** pull that hits the stop, typed or interactive:
  what history lacks here is the flag, not the shape. Settled before
  planning: no `--refresh-docs` passthrough on `discover` (it would
  have to be set before the human can know a conflict exists); the
  every-weight decline deferred (its composed command would carry the
  *rejected* selection). The test round's own call was the sharpest
  one: **absence assertions were rewritten as differential runs**,
  because "no recovery line appears" is green today and stays green
  with the feature deleted — the exact vacuity spec 0017 was burned
  by. 1343 tests. **The close-out gate itself was broken and the fix
  rides this branch**: `closeout-check.sh` piped `awk` straight into
  `grep -q`, which exits on its first match and closes the pipe —
  `awk` dies of SIGPIPE and `set -o pipefail` reports 141, so the gate
  refused a branch whose Shipped entry was present (exit 141, proved
  directly). Its docs/cli.md check had the same shape and failed in
  *both* directions, the worse one being a silently skipped check.
  Both now capture into a variable and grep a here-string; the fix is
  mutation-proved by deleting the Shipped entry and confirming the
  gate still refuses. **Never pipe a producer into `grep -q` under
  `pipefail`** — the pattern reads correct and fails by timing.
- **Session 26 (2026-09-03): spec 0021 quit at pull prompts.** Live
  trigger: a `discover 'minimax h3'` walk whose first three prompts
  each ended in `q = quit` and whose fourth — the file listing — read
  a typed `q` as a glob and answered with a no-match wall. **The cause
  was read off the transcript, not guessed**: no footer, no key line,
  and the *generic* `*Q4_K_M*` example proved the run took the **fits**
  path (`prompts.py:176`), which spec 0018 deliberately left untouched
  ("a listing that fits is untouched"); the tree frame rendering 51
  rows in one window proved the terminal was tall enough to reach it.
  Not an oversight — `docs/cli.md:307` documented exactly this outcome
  as a consequence of **offered keys only**. That rule survives; `q`
  was the wrong key to apply it to. `m`/`b`/`s` are frame-local, taught
  only inside a windowed listing; `q` is a property of the *walk*,
  taught by three stages before this prompt, so its silence read as a
  change of contract. The disambiguation argument still holds once `q`
  is *offered* there, and the literal-`q` escape hatch (`q,`, keys
  match the whole answer before the comma split) already existed.
  Second half, and the larger change: **a human's answer is not a
  fault.** `q` raised `PullUserError`, so pressing the advertised quit
  key printed `error [user input]:` at exit 2 — as did `n` at the size
  and every-weight confirms, while `remove` has always documented a
  declined confirmation as exit 0 and `discover`'s own three quit
  prompts return cleanly. One rule now: decline or quit at any pull
  prompt → one plain `nothing pulled: …` line on stdout, exit 0.
  `PullDeclined` sits **outside** the `PullError` hierarchy so
  `exit_for_pull_error` cannot reach it — asserted by a test, not left
  to prose, so no future fault domain can reclassify a decline.
  Absorbed the queued `TODO.md:39` item (EOF here escaped every handler
  and died with click's bare `Aborted!` at exit 1): the same Ctrl-D now
  splits on **stdin** — a terminal means a human answered (exit 0), no
  interactive stdin means nobody could (exit 2, naming the bypass).
  **stdin for answerability, stdout for frame shape**: two different
  questions that are allowed to disagree (`pull … | tee` from a
  keyboard). Two checkpoint adjudications, both the same shape as the
  spec itself — don't move the inconsistency one prompt down: the
  every-weight decline joined the rule, and so did Ctrl-D at the
  confirms, which until then would have kept saying "stdin is not
  interactive" *on a terminal*. **Found while implementing, not by any
  test**: click writes a prompt with no trailing newline and emits none
  on EOF (it echoes one only for hidden input), so the decline line
  landed *on* the prompt — `files to pull (…): nothing pulled: …` —
  true on a real terminal, not a runner artifact; both abort handlers
  now emit the newline. `prompts.py` crossed the cap and split on the
  concept seam, not the line count: `confirmations.py` took the y/N
  seam (a confirmation is one question with two answers and no frame),
  `chrome_lines` moved into `listing/frame.py`, which already owns what
  surrounds the rows, and a `PATTERN_PROMPT` literal that duplicated
  `pattern_prompt()`'s output byte for byte collapsed onto its renderer
  — one edit from the two disagreeing about the prompt the tool asks.
  Live-verified on a real pty against the real hub
  (`gpustack/bge-m3-GGUF`, whose 16-file listing takes the fits path):
  key line present, `q` and Ctrl-D exit 0, piped `q` still a pattern at
  exit 2, scripted EOF 1 → 2. The review round then measured the two
  mixed-stream cases, both reproduced here with a pty harness: `q` under
  `| tee` is a pattern (no key line was shown) while Ctrl-D there quits
  cleanly, and `echo q |` with a TTY stdout quits at 0 — so the spec's
  "only one scripted invocation changes" note was false and is
  corrected in place rather than edited away. **The review round's
  sharpest find was a consequence nobody had specced: Ctrl-C at a
  prompt now declines at exit 0**, because click folds
  `KeyboardInterrupt` into the same `Abort` as EOF. Accepted (Brian) —
  `remove` has said exactly that since 0010, no bytes have moved at
  either prompt, and `run_pull`'s own handler still owns the
  mid-transfer interrupt at 130; the line that matters is whether the
  transfer started, not which key was pressed. **Verifying it taught
  the durable fact**: `typer.prompt` comes from `typer._click.termui`,
  a *different module* from the `click` package's, so a first probe
  patching `click.termui.visible_prompt_func` proved nothing — it fell
  through to a real read and re-proved the EOF path. Two review claims
  were checked rather than taken: an unpinned `.strip()` on the fits
  frame reproduced exactly (removing it left all 1508 tests green), but
  a reported real-code frame overflow at 38x29/76x16/77x16 did **not** —
  a full 91x47 grid found zero on the real code and exactly those three
  under a mutation, so it was test vacuity, and the fix is the harness
  charging the prompt each frame actually asked plus those three points
  pinned, since a cross through two axes cannot reach a defect off both.
  **Brian then walked the trigger by hand** — `discover 'minimax h3'`
  → `4` → `0` → `1` — and the prompt that produced the report now
  offers `q = quit` and exits 0; Ctrl-C, Ctrl-D and a declined size
  confirmation all checked on the same walk. 1513 tests.
- **Spec 0022 shipped 2026-09-21 (PR #40): Hugging Face client compatibility.**
  Defines the supported client range as `>=1.26.0,<2` — 1.26 is the security
  floor for the `local_dir` path-containment fix — updates the exact lock from
  1.24.0 to the qualified 1.32.0 release, adds direct adapter-contract coverage
  plus floor/latest checks, and fills the roadmap's live-Hub gap with a weekly
  public canary. The floor and latest offline suites each pass 64 tests; the
  anonymous metadata/discovery/download canary passes on both endpoints; the
  full suite passes 1,528 tests with only its two opt-in canaries skipped; and
  `pip-audit` reports no known vulnerabilities at the lock or support floor.
  Four mutation checks prove the new contracts reject a changed
  `files_metadata` call, ambient-token use, a missing matrix override, and a
  post-override command that could resynchronize the lock.
- **Spec 0023 shipped 2026-09-30 (PR #44): archive status in file listings.**
  Show per-directory coverage and per-file status in the shared pull
  picker. Plan approved; implemented in 17 files (one existing quit-test
  assertion updated for the annotated page budget). 105 new tests use
  temporary archives. A real 80x24 PTY checked summary,
  expanded paging, return to summary, and quit with tiny payloads.
  No mounted models used. Final full gate: 1,634 passed, two live
  canaries skipped, Ruff and native/Linux mypy clean. Reviews found
  historical documentation-path ambiguity; the human approved unavailable
  status for structurally ambiguous documentation paths. The correction
  passes historical-alias regressions. Standard, adversarial, and manual
  security reviews report no remaining findings. A later review round
  found seven load-bearing guards that survived deletion (roll-up and
  fits-path frame budgets, secondary markers, the no-size fallback,
  header scrubbing): all now mutation-proved. It also found that on an
  unconverted archive, `discover` would label a quant `[not archived]`
  and then crash at exit 1 on pull's conversion gate (the crash
  predates this spec). The picker now withholds status there, and the
  gate maps to exit 2.
  See spec 0023 phase handoff.
- **Session 28 (2026-10-20, PR #59): spec 0024 `pull --revision`.** Live
  trigger: `turboderp/GLM-5.3-Flash-exl3` keeps each EXL3 quant on its
  own branch, and `main` holds 7 calibration files (~0 GiB) while
  `4.05bpw` holds the 153.8 GiB model. A default pull archived the wrong
  tree at exit 0. `--revision` resolves a branch, tag, or full SHA in
  the single `model_info` call; only the hub's 40-hex commit reaches
  downloads, records, and composed commands (`--revision <sha>`, never
  the branch). No schema change. `revision.py` owns the 40-hex rule;
  the `--plan` branch moved to `cli/pull_exec/plan_run.py` to keep
  `flow.py` under the cap. **The review round's headline find was a
  claim in the spec itself**: "a second branch hits the immutability
  stop" held only for colliding names. Two branches with different
  shard counts plus a same-size hashless `config.json` merged at exit 0
  into one artifact whose `revision` named only the newer commit (both
  reviewers reproduced it). Brian chose to refuse:
  `revision_guard.py` stops a `--revision` pull into an artifact recorded
  at another commit (exit 5, during planning), and default-branch pulls
  are left alone. Security review found `--revision ..` normalized away
  by httpx into a default-branch read; refused at exit 2. Durable
  lesson: **a non-goal that cites an existing protection is a claim, and
  claims need a test** — this one had none, which is how it got past
  the plan round. Mutation-proved: the guard and its two call sites, plus
  the positional no-revision call on the interactive path (that last
  one first survived the whole suite). Live: GLM `--plan` by branch and
  by SHA, bad branch exit 2, canary green. 1727 tests.
- **Session 29 (2026-10-23, PR #60): spec 0025 same-repo pull guard.**
  Two pulls of one repo shared a staging leaf and a record: the first to
  finish deleted the leaf under the second (exit 3), and the later
  `save_record` overwrote the earlier from a stale copy. A pull now
  claims its repo with an `O_EXCL` marker in its staging leaf before
  planning reads the record; a second pull of that repo is refused at
  exit 3, naming the holder. Same host + dead pid is stale and cleared;
  another host's marker is reported with its path and left for the
  human (the 0019 posture). **Live-verified from two client machines
  (macOS `smbfs`, Linux `cifs`) against one NAS share**, in a scratch
  archive beside the real one: refusal in both directions, `kill -9`
  recovery same-host (automatic) and cross-host (manual `rm`). The
  second review round's headline was a regression the new SIGTERM /
  SIGHUP unwind introduced: **it overrode an inherited `SIG_IGN`, so
  `nohup` pulls died on hangup** — check `signal.getsignal` before
  installing a handler. Also: click folds *any* `KeyboardInterrupt`
  inside a prompt into `Abort`, so a `kill` at a y/N read as the human's
  decline; the prompt now asks the handler which signal arrived.
  **`CliRunner` installs its own `visible_prompt_func` for the length of
  `invoke`**, overwriting a test's patch of it — deliver an in-prompt
  event through the runner's stdin (`typer.testing.make_input_stream`)
  instead. Brian's calls: signal at a prompt exits 128+n; a marker with
  this process's own pid is stale (pid-1 containers). Every guard
  mutation-proved (19 across both rounds). 1835 tests.
- **Session 32 (2026-11-06, PRs #72, #73, #74): issue #69 media
  roles and spec 0026 `pull --progress` shipped.** #69 added the
  `diffusion` / `video` / `image` roles and bumped the record schema to
  v4 (Brian's call), so a v3 tool reports such a record as newer rather
  than corrupt. Spec 0026's live-use trigger: agents archive models
  with `pull`, and off a TTY a multi-GiB shard was one line followed by
  minutes of silence. **The issue's proposed mechanism was wrong, and
  research before the plan caught it**: sampling the partial file's
  size fails on Xet, where the `.incomplete` file sits at 0 bytes and
  then jumps. Progress comes instead from the client's public
  `tqdm_class` argument and its duck-typed `update_transfer` calls,
  pinned by an offline contract test at the floor and the lock. Two
  review rounds earned their keep. The first found reused-file credit
  inflating the rate and estimate (a stalled resumed pull read
  `1.7 GiB/s, ~30s left`), and files copied from the local HF cache
  moving zero network bytes, invisible to the meter. The second found
  that a ticker thread unable to start failed the whole pull.
  Hard-won facts:
  - **the client draws no bars on a Python pty** in any mode, not even
    for a bare `hf_hub_download`, so suppressed bars cannot be shown
    live there. A real PTY over `ssh -tt` does draw them, and that run
    closed the check: bars without the flag, none with it;
  - **a live canary must prove which path it took**: the Xet canary
    passed over plain HTTP until it spied on `xet_get`;
  - **back up mutation targets by full path**: two files named
    `flow.py` collided and a "restore" overwrote one with the other.

  `gh issue develop` links a branch to its issue, so merging the
  partial PR #73 closed #70 despite saying "Part of #70"; it was
  reopened. 2,035 tests.
- **Session 33 (2026-11-20, PR #79): spec 0027 `pull --replace`, keep
  the superseded copy.** Live trigger: a re-pull of `tencent/Hy4-flash`
  stopped on a changed `chat_template.jinja` with "requires an explicit
  choice" and no way to make that choice. `--refresh-docs` did not
  apply, because `is_doc_file` covers only README/LICENSE-class
  files, and the only recovery was `remove` plus a re-pull, which
  deletes the template that shipped with the weights. `is_doc_file` was
  deliberately **not** widened: it also drives auto-include, doc
  relocation and status labels. Brian's calls:
  - keep the old copy (dated name, locked, recorded);
  - no collecting every conflict before the stop;
  - widen the weight list;
  - the doc stop keeps `--refresh-docs`;
  - accept a `Revision` column changing every `MODEL-RECORD.md`;
  - one PR, not two. A PR 1 alone would have shipped a stop naming a
    flag that did not exist yet.

  The planner's durable finding: **a superseded copy stays in
  `artifact.files`**, so the six readers that walk that list (verify,
  manifest, unrecorded scan, remove, migrate, planning) cover it with
  no code change, and a v4 tool still loads the record (`extra="allow"`).
  It also caught a draft criterion that could not hold: a crash between
  the rename-aside and the move leaves a record naming a missing path.
  The fix is recovery at planning: on-disk content is classified as
  absent / matches record / matches hub / neither. **Pass 6's code was
  written before its tests** (out of order), so red was proven by 20
  scratch-copy mutations instead; every test is killed by at least one.
  Run that way, the CLI layer had no defect.

  The review round (reviewer plus adversarial) earned its keep:
  - **Crash recovery could claim a hub file named like a dated copy as
    the old copy**, writing a duplicate record path and blocking every
    later re-pull. Fix: recovery excludes this pull's targets.
  - **Six guards survived deletion.** All are now mutation-proved.
  - **`--plan` called a recovery "already archived"** while the real
    run would write the record.
  - **The `--revision` claim was wrong.** "Cannot reach a replacement"
    was the session-28 lesson again: the guard compares only the
    artifact's latest commit.

  Brian's three calls from that round:
  - widen the weight list again, including split shapes;
  - keep an intermediate version when upstream moved after a crash,
    but only with the leftover dated copy as evidence, since without it
    the bytes may be damage;
  - an overlong name gets a plain stop naming `remove`.

  `pull_replace.py` split at the cap (`replace_resolve.py` holds the
  on-disk classification). Queued: the pre-0027 hash-less
  adopt-after-crash gap. 2,286 tests.
- **Session 35 (2026-11-30, PR #81): spec 0029 capped pulls defer over-limit
  files.** Live trigger: Hy4-flash GGUF repos hold shards over the
  client's 50 GB plain-HTTP limit, and spec 0028 refused the whole
  capped pull, leaving nothing to run while the link was busy. Now the
  capped pull defers those files and ends with the command that fetches
  them uncapped later. **The review round rewrote the follow-up**: the
  first version named only the deferred files, and both reviewers
  reproduced a successful capped pull deleting a deferred shard an
  earlier uncapped pull had fully staged (a regression against `main`,
  which refused); the adversarial reviewer added a follow-up landing in
  another artifact (`hf-snapshot/` beside `gguf/`), a pasted `--plan`
  command clearing staged capped bytes, and a duplicate README after a
  `--whole-repo` refusal. One change fixed most of it: the follow-up is
  the capped pull's own shape without the cap, so its selection
  contains the capped one's and staged bytes are reused, not cleared;
  and a capped pull that deferred files keeps its staging leaf. Durable
  lesson: **a recovery command should replay the pull's shape, not
  enumerate its remainder** — a remainder has a different shape, and
  shape decides the artifact, the doc layout and what staging holds.
  The plan round corrected two spec claims before any code: an
  always-pinned `--revision` in the follow-up would hit the 0024 guard
  after a no-op re-pull, which writes no record (pin only when given),
  and an `--include` follow-up to a `--whole-repo` pull would archive a
  second README at the relocated path. Brian's calls: exit 0 when files
  were deferred; a docs-only remainder still refuses. Deferral happens
  in `prepare_pull` right after `plan_downloads`, so archived and
  adoptable files are never deferred, and the totals, disk check and
  size question see only the fetched set (the every-weight question
  still counts the whole selection, by Brian's call). Pass 0 moved the size question to `pull_preflight` and
  `run_pull`'s closures to `pull_exec/callbacks.py`, both files back
  under the cap. Test-first's own helper found the contract's lead-in
  contains `env -u`, so it located the wrong command: split at the last
  `env -u` before `llm-preserver pull`. **Round 2 found the redesign's
  own gaps**: the same-shape follow-up re-plans every archived file, so
  an upstream re-upload dead-ended it at exit 5 (now pinned to the
  archived artifact's commit, which the `--revision` guard accepts by
  construction), and keeping staging on *every* deferral made `verify`
  call a healthy pull an abandoned download while its docs pointed at
  `remove` (now kept only for a complete staged deferred file, via the
  existing `already_staged_bytes` rule). 42 guard mutations, all killed.
  2,648 tests.
- **Session 34 (2026-11-29, PR #80): spec 0028 `pull --max-rate`.**
  Brian's ask: a bandwidth limiter so pulls do not use up the link.
  Research before the spec decided the design: hf_xet has no
  bandwidth setting (a string listing of the compiled module, then
  xet-core's source at v1.6.0 and main), but `http_get` calls
  `update_transfer` synchronously inside its read loop, so a pause
  there slows the read itself. Capped downloads therefore override
  `constants.HF_HUB_DISABLE_XET` and `DOWNLOAD_CHUNK_SIZE` around each
  call (`hub/http_path.py`, restored in `finally`; setting the env var
  was impossible because the CLI imports huggingface_hub before Typer
  parses the flag) and pace with a GCRA bucket. Three review rounds,
  each finding reproduced before fixing:
  - **The read size is the burst size.** One-second reads let the
    sender run at 11.7x the cap for 200 ms and then idle, because
    each pause reopens the TCP window by one whole chunk. Reads are
    now 100 ms of the cap; a server-side send-timing test pins it,
    with a one-second control that must burst.
  - **A recovery command can trigger an existing bug.** The first
    over-50 GB recovery told the human to paste an uncapped
    `--include` pull, which clears the whole staging leaf (the queued
    staging bug) and threw away the capped pull's staged files. Brian
    chose refusing before any transfer instead.
  - **"Uncapped" must mean uncapped in the pasting shell.** A flag cap
    over an exported variable printed a command that ran capped again;
    the prefix is now unconditional.
  Brian's calls: bytes with binary K/M/G, bare numbers refused, no off
  switch, 64K floor, refuse-before-transfer. Hard-won: tqdm checks
  keywords only when a bar renders, so a keyword-filter test built
  with `disable=True` passes with the filter deleted; and a mutation
  that sets a 1 B/s cap with real sleeps hangs the run, so mutation
  scripts need per-run timeouts. `hub/client.py` is at exactly 300
  lines (queued in TODO). 2,560 tests.
- **Session 36 (2026-12-10, PR #86): spec 0030 Xet integrity
  fallback, issue #85.** Trigger: a CIFS-backed pull got a *different*
  wrong SHA-256 from Xet on each attempt at one 12.5 GB shard. Xet
  logged nothing, and the hash gate kept both out. The lock said hf-xet
  1.6.0 while the tool ran 1.8.0: `uv tool install` ignores `uv.lock`.
  Shipped: a direct `hf-xet>=1.8.2,<1.9` pin with a lock-honoring README
  install; versions logged per pull and recorded per file (schema v6);
  one plain-HTTP retry per mismatched file. Brian's calls: range plus
  lock-honoring install, not `==` pins (keeps spec 0022's floor/latest
  matrix); record plus log; automatic retry with no new flag; and from
  the review round, re-fetch *reused* bytes even on a plain-HTTP pull.
  Hard-won facts:
  - **The tool cannot know the client used Xet.** The choice happens
    inside `hf_hub_download` from a HEAD the tool never sees, so the
    label is `client-default`, never `xet`. What it *can* know is when
    Xet is off: a cap, `HF_HUB_DISABLE_XET`, or no `hf-xet`
    distribution.
  - **A retry needs `force_download=True`.** Without it local-dir mode
    copies the file back from the global cache, so the "retry" hands
    back the same corrupt bytes and never touches the network.
  - **`force_download` wraps a failed HEAD in a bare `ValueError`**
    ("Force download failed…"), with the real error as `__cause__`.
    Map by cause, or a dropped link during recovery is a traceback.
  - **A workflow pin test must parse the shell command**, not search
    the file: the new contract files sat on lines the `\` continuation
    never reached, and the substring test passed. Both reviewers found
    it.
  - `client.py` is at 297 lines again (queued in TODO).
  Owed: a live pull to the CIFS archive.
- **Session 37 (2026-12-10): ADRs 0004, 0005, 0006 accepted.** Goal:
  an upstream model or engine repo vanishing must never leave an
  unusable model. 0004 archives engine source repos (`sources/`, bare,
  never pruned, pinned refs) and records **pairings** (engine commit +
  every model file the route loads + verbatim launch line + templates),
  `proven` only after a tool-run offline load test; prerequisites are
  the rebuilding agent's job, not the archive's. 0005 makes new
  commands agent-first (`--json` envelope with `next` argv, no
  prompts, `--plan`). 0006 admits the user's own quants, merges, and
  fine-tunes as versioned `@<namespace>/<name>` artifacts with a
  recipe pinned to archived inputs, reversing the 2026-11-05 import
  non-goal for recipe-backed artifacts only. Every new structure
  carries `schema_version`; every cross-link is a typed, pinned
  reference; reverse links are derived. Next spec (0031): engine
  sources, per TODO.md's ordered list (spec 0002's later adapter
  phases and the TUI nice-to-haves remain queued there). Also queued from live use:
  goal-definitive archiving (capability report in `status`) and the
  file-kind dictionary.
- Specs: `0000` evergreen (revised 2026-12-10); `0002` runtime views
  paused — phase 1 shipped (PR #20), later adapters open;
  0005–0014 shipped; `0016` draft; `0017` shipped; `0018` shipped;
  `0019` shipped; `0020` shipped (PR #36); `0021` shipped (PR #39);
  `0022` shipped (PR #40); `0023` shipped (PR #44); `0024` shipped (PR #59);
  `0025` shipped (PR #60); `0026` shipped (PRs #73, #74); `0027`
  shipping (PR #79); `0028` shipping (PR #80); `0029` shipping (PR #81); `0030`
  shipping (PR #86).
- Design stance (revised with 0000, 2026-07-13): no LLM and no tool
  judgment inside the tool — deterministic product, so no `/eval`.
  Discovery may pass through hub search/tree facts for the human to
  pick from, but every pull still targets an exact repo id the
  human chose, and the tool never ranks, selects, or auto-pulls.
- Public-facing framing rule: avoid "against future access
  restrictions" / threat-prediction phrasing in repo docs — neutral
  durability/offline language only (Brian, 2026-07-09).
- Personal-context rule (2026-07-11): homelab/infrastructure
  specifics (storage hosts, mount paths, hardware inventory, private
  note names) stay out of repo files — including these session
  notes. Generic phrasing only ("a NAS path", "a 24GB GPU").
