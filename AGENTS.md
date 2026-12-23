# Project: llm-preserver

CLI tool that archives local LLMs for long-term offline use.
It pulls model artifacts (GGUF quants, full Hugging Face snapshots)
from model hubs into a runtime-independent local archive, and preserves
everything needed to still run them later: weights, tokenizer/
config/chat template, license + model card, source URL, SHA256
checksums, a per-model record, and offline smoke tests. Design source:
"Local AI Model Preservation Plan" (Obsidian vault, Research/AI) —
summarized in `docs/specs/0000-product.md`.

Specs use **local-only numbering** (no GitHub issues): next number =
highest existing 4-digit prefix in `docs/specs/` + 1; branches are
`spec-NNNN-<slug>`. See `docs/specs/README.md` → "Local-only mode".

This repo is **public** on GitHub (`github.com/bbirkinbine/llm-preserver`,
public since 2026-12-17). Every change is world-readable from commit #1.

`AGENTS.md` is the canonical contract for every agent (Claude Code,
Codex, Pi). `CLAUDE.md` is a one-line `@AGENTS.md` import. The block
between the `agentic-scaffold:standing-rules` markers is refreshed by
`agentic-scaffold` `--update`; everything else here is project-owned.

> **Profiles.** This file ships in every bootstrap profile and describes
> the full workflow surface. Some slash commands and `docs/` files it
> mentions install only under the richer profiles (`--python-core` or
> `--full`); on a thinner install, treat those as "available if enabled"
> rather than guaranteed present.

**Standing rules live in this file.** The managed "Standing rules"
block (git workflow, commit style, public-repo hygiene, Python code
conventions, agent-legible code, external-reference provenance) comes
from the scaffold; "Project-local migrated rules" after it holds this
project's additions and says where they take precedence. When the
human corrects a recurring mistake, encode the fix in this file in the
same change — standing instructions are the error log that compounds.

**Personal preferences stay out of the shared files.** Machine-local or
per-person overrides go in `CLAUDE.local.md` (instructions) and
`.claude/settings.local.json` (settings) — both gitignored by the
scaffold. This file, `.claude/settings.json`, and `.agentic/` are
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
commit on your own (see Git workflow, below). If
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
- **Implement.** You must already be on a feature branch (see Git
  workflow, below). Write the minimum code to make the tests pass.
  External-authority values follow "External-reference provenance",
  below.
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
  (TODO.md's "Next spec" header, the open-work block below)
  update on the same branch (Brian, 2026-07-13).
- **Close-out rides the feature PR — this is mechanically enforced**
  (Brian, 2026-07-13; made a hard gate 2026-08-11 after spec 0017
  broke it). The status-to-shipped flip, the TODO.md **`## Shipped`**
  entry, and the `docs/session-notes.md` entry go on the feature branch as
  its last commit once the PR is open (the PR number exists from that
  point; "shipped" in a merged PR is self-fulfilling). **Never open a
  follow-up PR for close-out bookkeeping** — spec 0017 did, and wasted
  a review cycle on text that belonged in the PR that was already open.
  `/review-check` now runs `.agentic/hooks/closeout-check.sh`, which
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
  "Secrets must not enter the context window" (standing rules, below)
  is the other half of this layer.
- **Status line** (`.agentic/hooks/statusline.sh`) keeps branch · model · context %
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
- **PreToolUse** (`protect-paths.sh`) refuses edits to paths listed in
  the project-owned `.agentic/protected-paths`.
- **PostToolUse** (`format-after-edit.sh`) formats after every
  Edit/Write by default;
  `/review-check` and CI remain the hard gates. If bootstrap was run with
  `--strict-hooks`, this hook also runs `ruff check` + `mypy` after every
  edit. A second PostToolUse hook (`specs-status.sh`) regenerates the
  `## Status` dashboard in `docs/specs/README.md` whenever a spec file
  under `docs/specs/` is created or edited, so the struck-through/live
  status list stays current without a manual step. It only ever rewrites
  its own generated block; the spec `**Status:**` lines remain the source
  of truth.
- **Close-out gate** (`.agentic/hooks/closeout-check.sh`, run by
  `/review-check` and CI's `closeout` job) refuses to call a
  `spec-NNNN-` branch ready while the spec still says `draft` or
  `shipping`, the dashboard is stale, TODO has no `## Shipped` entry,
  `docs/session-notes.md` has no note for the spec, or a CLI diff left
  `docs/cli.md` untouched. The last three are llm-preserver additions
  patched into the managed script until agentic-scaffold#77 gives
  projects an extension point. Added after spec
  0017 opened and merged a PR with all of that outstanding, then needed
  a second PR to fix it — the standing rule was already written and was
  skipped anyway, which is the argument for a check rather than louder
  prose.
- **SessionStart (compact)** (`context-reminder.sh`) injects a reminder
  to preserve the active spec path, branch, and modified-file list
  through compaction.
- **Stop** (`gate-on-stop.sh`; not installed here — this project runs
  with `--no-stop-gate`) blocks ending a turn
  while `src/` has pending changes and ruff/mypy/pytest are red —
  `/review-check` made mechanical. Note: Claude Code overrides a Stop
  hook after 8 consecutive blocks, so the gate is a strong nudge, not an
  unbounded guarantee; `/goal` and a fresh verification subagent sit
  above it (see `WORKFLOW.md` → "The completion ladder").
- **pre-commit** blocks commits on `main` (`no-commit-to-branch`) and
  scans for secrets (`gitleaks`, `detect-private-key`). A `commit-msg`
  hook (`.agentic/hooks/strip-ai-attribution.sh`) is the mechanical backstop for the
  no-AI-attribution rule (standing rules → Code / commit style): it strips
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

## Shared workflow protocols

These defaults are authoritative for every phase workflow.

### Active-spec resolution

Resolve the active feature spec in this order:

1. If the arguments name a spec, require exactly one existing feature markdown
   path under `docs/specs/`.
2. Otherwise derive the number from `spec-NNNN-<slug>` (local mode) or
   `<issue-number>-<slug>` (issue mode), zero-pad it, and require exactly one
   `docs/specs/NNNN-*.md` match.
3. Otherwise require exactly one feature spec with `**Status:** shipping`.

On zero, multiple, ambiguous, or nonexistent matches, stop, list candidates,
and request an explicit path. Never choose the highest number: numbers are
identities, not sequence. `0000-product.md` is context, never the active spec.

### Checkpoint report

End every deliberate stop with: what completed; why it stopped; what you need
from the human; the exact command or reply that continues. Omit empty fields.
Write it, like any summary for the human, in short plain sentences: main
clause first, one fact per sentence, active voice; define any term the human
may not know. Keep every fact and every hedge ("may have failed"); shorter
must not mean less.

### Approval matrix

The one approval policy; other files add only their own exceptions.

- **Runs without asking** once the plan (or Small spec) is approved:
  reversible in-plan work: planned edits; gates, tests, linters, formatters;
  installing plan-named dependencies (lockfile included); local reads; the
  feature branch; re-reviews; in-scope fixes; and, once `gh pr view` shows
  the PR `MERGED`, the post-merge cleanup in Git workflow → After the merge.
- **Stop and ask:** spec approval, plan approval, scope expansion (a file,
  behavior, or dependency the plan does not name), and `[ask-user]` or
  `[DECISION NEEDED]` items.
- **Explicit approval:** commit; push; PR create or merge; destructive acts
  (deleting branches or data, history rewrite, force-push); repo, CI, or
  protection settings; network publishing; activating local delegation;
  handoff temporary commits (`/delegate`). "Commit and push" grants both, and
  also opening that feature's PR, turning on delete-branch-on-merge when it
  is off, and watching CI (Git workflow → Pull requests); a commit grant
  excludes push. Each commit needs its own approval unless the
  human grants commits for the rest of one feature, recorded in its spec's
  `## Standing decisions`; no grant covers force-push or merge.

### Semantic change set

All semantic reviews (`/analyze`, both reviewers, and enabled specialists) use
the same complete change set:

1. Resolve the integration base: configured review/PR target, else the remote
   default branch's symbolic ref, else local `main`, then `master`. A feature
   branch's tracking ref is not its integration base. If no unique base
   resolves, stop and request one.
2. Compute the merge-base of that ref and `HEAD`.
3. Inspect `git diff --find-renames <merge-base> --`, including committed,
   staged, and unstaged tracked changes.
4. Inspect `git status --short` and the contents of every path from
   `git ls-files --others --exclude-standard`; report policy-denied reads.

Pass the spec path, base, merge-base, status, and untracked manifest to each
reviewer. An explicit `<base>..<head>` requests a committed-range review that
may omit working-tree changes; disclose that limitation. Never default to
`git diff main...HEAD` or a merge-base-to-`HEAD` diff because both omit current
work.

## Open work / current state (updated 2026-12-23, session 47)

- **Session notes live in [`docs/session-notes.md`](docs/session-notes.md).**
  Read the newest entry there for history and hard-won facts; add one
  per shipped spec (the close-out gate checks for it).
- **Session 37 (2026-12-10):** ADRs 0004 (engine sources + pairings),
  0005 (agent-first command contract), and 0006 (produced artifacts)
  accepted (PR #87). Repo moved to the current agentic-scaffold harness
  (`.agentic/` toolchain and hooks, `AGENTS.md` canonical, Codex and Pi
  surfaces). Local gap fixes, each marked in place, cover
  agentic-scaffold #76 (`shipped (PR #N)`), #77 (project close-out
  checks), #78 (settings misclassified), #79 (deptry), #80 (this file's
  size), and #81 (invalid `--no-stop-gate` settings). Re-check those
  markers after every `--update` until the issues close.
- **Spec 0031 (engine sources, ADR 0004) shipped in PR #90** on
  `spec-0031-engine-sources`; a live run on a network-share archive
  was owed after merge. Spec 0032 (migrate keeps
  local derivatives, raises a stale marker) shipped in PR #91; running
  `migrate` on the owner's archive is owed after merge, then
  `sources add` there. Spec 0033 (pairings) shipped in PR #93;
  the first real pairings were recorded on the owner's archive (2026-12-11). Spec 0034 (source upkeep: sync failures recorded, packed fetches, forward-compatible `sources.json` / `pairing.json` reading) shipped in PR #94; every host using an archive upgrades once after it, since `sources.json` moves to schema 2. Spec 0035 (`pair test`, the offline load test, ADR 0004 follow-on 3) shipped in PR #95; it needs Linux with `bwrap`; the first real run passed on the owner's archive (2026-12-12). Spec 0036 (produced artifacts, first half: `admit`, `@NS/NAME/v<N>` versions, archive marker 4) shipped in PR #97; every host using an archive upgrades before the first `admit`, which raises the marker to 4. Spec 0037 (pairings and `pair test` on produced versions; `pairing.json` schema 2; version 0.4.0) shipped in PR #99; every host sharing an archive upgrades before the first produced pairing, because a 0.3.0 host's `remove --version` does not check pairings. Spec 0038 (stored aux inputs, copied license files, recipe schema 2, version 0.5.0) shipped in PR #100; every host sharing an archive upgrades before the first admit with 0.5.0, because a 0.4.0 host's `admit` into the same id writes a duplicate version. Version 0.5.1 (2026-12-13, no spec) moves stored aux copies from `recipe/aux/` to `recipe/auxiliary/`, since an SMB share mangles the reserved name `aux` and `verify` read it as drift; `admit` now refuses reserved Windows names in every owner-chosen path. Every host upgrades to 0.5.1 before the next `admit --store-aux`. Spec 0039 (lineage walk in `show`, version 0.5.2) shipped in PR #103. Spec 0040 (remove `views`, `discover --match-ollama`, and `migrate --view-dest`; version 0.6.0) shipped in PR #106; no archive format change, so hosts upgrade in any order. Version 0.6.1 (2026-12-18, no spec, issue #104) maps a Xet download that dies with a bare `RuntimeError` to a local-environment stop (exit 3) that names the staging directory when the file could not be written; no archive format change; shipped in PR #109. Spec 0041 (shard-set coverage, pull scope, and `--json` on `status`, `show`, and `verify`; record schema 8; version 0.7.0) shipped in PR #110; every host sharing an archive upgrades before any of them writes to it with 0.7.0, because an older tool shows a schema 8 hub record as newer but still writes: its `remove` keeps a stale `whole-repo` scope, its `admit` can write a duplicate version, and it does not check a version 0.7.0 admitted (the 0.7.0 upgrade rule in `docs/cli.md`). Spec 0042 (partly paired shard sets, issue #111; version 0.7.1) shipped in PR #112; no archive format change, but `remove` guards a shard a pairing leaves out only on hosts that run 0.7.1; Spec 0043 (explained shard gaps, the rest of issue #108; version 0.7.2) shipped in PR #113: a partial shard set names the pairing that uses it, derived from pairings instead of a `gap` command; no archive format change. Version 0.7.3 (2026-12-23, no spec, issue #114) words an unrecognized shard set as `uncounted`, says why, and counts the complete sets beside it; no archive format change. The next free spec number is 0044.
- **Releases** (Brian, 2026-12-10; revised 2026-12-17, when the repo
  went public): the version is `version` in `pyproject.toml`, SemVer,
  staying 0.x. Bump MINOR when the archive format or a command group
  changes, PATCH for fixes. Each version bump that merges gets an
  annotated `v`-prefixed tag on its merge commit and a GitHub Release
  whose notes say what changed and what an existing archive or host
  must do. Tagging and publishing need the human's explicit approval;
  ask once the PR is merged, and do not list a tag as owed before
  then. Tags exist for `v0.1.0` (`44b34f7`, the last marker-2 tool)
  and from `v0.6.0` on; 0.2.0 through 0.5.2 shipped untagged while the
  repo was private and stay that way.

- Specs: `0000` evergreen (revised 2026-12-10); `0002` runtime views
  superseded-by-0040 (phase 1 shipped in PR #20, removed by 0040);
  0005–0014 shipped; `0016` draft; `0017` shipped; `0018` shipped;
  `0019` shipped; `0020` shipped (PR #36); `0021` shipped (PR #39);
  `0022` shipped (PR #40); `0023` shipped (PR #44); `0024` shipped (PR #59);
  `0025` shipped (PR #60); `0026` shipped (PRs #73, #74); `0027`
  shipping (PR #79); `0028` shipping (PR #80); `0029` shipping (PR #81); `0030`
  shipping (PR #86); `0031` shipped (PR #90); `0032` shipped (PR #91); `0033` shipped (PR #93); `0034` shipped (PR #94); `0035` shipped (PR #95); `0036` shipped (PR #97); `0037` shipped (PR #99); `0038` shipped (PR #100); `0039` shipped (PR #103); `0040` shipped (PR #106); `0041` shipped (PR #110); `0042` shipped (PR #112); `0043` shipped (PR #113).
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

<!-- agentic-scaffold:standing-rules:start -->

## Standing rules

These rules are authoritative for every client. They live here once
rather than in duplicate client-specific policy files. Do not
hand-edit this marked block;
`bootstrap.sh --update` refreshes it while preserving content outside
the markers.

---


# Write code that agents (including you) can verify

Prefer the design a fresh session can run and check without tribal
knowledge.

- **Readable structure.** Prefer descriptive names, simple control flow, and
  direct data-in/data-out interfaces. Where the choice is free, avoid
  metaprogramming, hidden dispatch, threaded flag arguments, and indirection
  that makes callers hard to trace.
- **Observable output.** Log meaningful state transitions to stdout or the
  project logger so a session can run the code and *see* what happened.
  Example: a dev-mode email sender that prints the message to stdout lets an
  agent verify a sign-up flow with no mailbox access.
- **Loud, specific failures.** Error messages name the input and the
  expectation that failed; they are the next session's debugging channel.
- **Hardened tools.** Internal scripts and CLI helpers validate their
  arguments and have a `--help` that states intent; a future agent will call
  them with plausible-but-wrong arguments.

---

# Code / commit style

- No AI `Co-Authored-By`, generated-by-client, or other AI-attribution text in
  files, comments, commits, or PRs; the top-level README is the sole notice.
- Match the log: short imperative subject and a why-focused body when needed.
  Do not introduce conventional-commit prefixes unless the log uses them.
- Reference the spec under `docs/specs/` when applicable.
- Avoid emojis in repo files.
- Avoid the words *genuinely*, *straightforward*, *actually* in prose.
- Direct, technical tone.

## Mistakes feed back into the rules

Encode a human correction to a recurring agent mistake in `AGENTS.md` in the
same change. Review findings count: when `/review` or `/review-adversarial`
raises the same finding on a second feature, add the missing rule while fixing
it. One occurrence is a mistake; two indicate a missing rule. State the rule
as the correct action ("call the v2 client"), not only the prohibition
("don't call the v1 API"); a ban alone leaves the agent guessing what to do
instead.

---

# External-reference provenance (implement phase)

Any value or claim whose correctness depends on matching an external
authority — listed in the spec's `## External references` section — must
be populated by an in-session retrieval from the declared source URL,
with the retrieval date + license pinned in a header comment near where the value is
defined. Reconstructing such values from training is the fabrication
failure the spec template warns against — if the source isn't fetchable,
the spec's provenance is wrong; fix the spec, not the code.

Copyleft-licensed sources (GPL/AGPL/LGPL) are consult-only in a
permissive repo: do not copy their content verbatim and do not check the
project into `vendor/`. See `docs/specs/README.md` `## External
references` for the categories this covers and the license
compatibility rules.

---

# Git workflow

**Every change gets its own branch; never edit feature or fix code on `main`.**
Create it as soon as a spec or issue exists, without waiting to be asked.

## Branch naming

- Local spec mode: `spec-NNNN-<slug>`, where `NNNN` is the spec number.
- XS work without a spec: `<type>/<slug>`, where type is `feat`, `fix`,
  `chore`, `docs`, or `refactor`; never invent a spec number.
- Opt-in issue mode (record it in `AGENTS.md`): work beyond XS gets an issue,
  matching spec number, and `<issue-number>-<slug>` branch. Prefer
  `gh issue develop <N> --name <N>-<slug> --checkout` to preserve GitHub
  linkage.
- In either mode, the shared number links the work item, branch, and PR. It is
  an identity, not execution order; gaps are expected. See
  `docs/specs/README.md` → "Numbering".

One branch per spec / unit of work.

## One writing agent per checkout

A checkout has one session editing it. A second agent that will edit files
starts in its own worktree on its own branch (`git worktree add
../<repo>-<branch> -b <branch>`; see `docs/parallel-agents.md` where installed)
and removes it after the PR merges. If a session starts with uncommitted changes
it did not make, ask before editing; the SessionStart warning flags them.

## Before the Implement phase

Run `git branch --show-current`; on `main` or `master`, stop and branch. The
SessionStart warning and `no-commit-to-branch` hook are only backstops.

## Commits and pushes

Commit and push only as `AGENTS.md` → **Approval matrix** allows: make the
change, show `git status` and `git diff`, then wait.

## Pull requests

Run `/review` and `.agentic/hooks/closeout-check.sh`. Before the first PR in a
GitHub-backed repo, check `gh repo view --json deleteBranchOnMerge`. If
it is false, run `gh repo edit --delete-branch-on-merge` and say so.

Open the PR from the terminal: `gh pr create --base <base> --title "<subject>"
--body-file -`. Do not open a browser draft (`--web`), and do not show the
title or body for approval first; the reviewed commits are the draft. Write
the body to the sections of `.github/pull_request_template.md`, because
`--body-file` skips the template; fill **Merge danger** from the diff. In issue
mode, put `Closes #<issue-number>` in the PR body; omit it in local mode.

Then watch CI with `gh pr checks <number> --watch`. On a failing check, fix the
cause on the branch, rerun the gate, push, and watch again. Report to the human
only when every check passes, and give the PR URL. Merging stays theirs.

### After the merge

When the human reports a merge, verify it first:
`gh pr view <number> --json state` must return `MERGED`. Then clean up:

```bash
git switch <default-branch> && git pull --ff-only
git branch -d <branch>   # -d refuses an unmerged branch; never -D here
git fetch --prune
git worktree remove ../<repo>-<branch>   # only if the branch had a worktree
```

With delete-branch-on-merge on, GitHub has already removed the remote branch.

### Close-tasks ride in the PR they belong to

Finish bookkeeping on the feature branch before opening or merging its PR:
mark the spec `shipped`, regenerate `docs/specs/README.md`, update the
`AGENTS.md` current-state block, and tick related items. In an open PR,
`shipped` means "ships when merged."

Run `.agentic/hooks/closeout-check.sh` before opening the PR. CI rejects
numbered feature branches whose spec remains `draft`/`shipping` or dashboard
is stale; it does not verify the current-state prose.

Do not open a cleanup-only PR after merge. Fold missed bookkeeping into the
next related PR unless the cleanup adds independent standing value.

---

# Secrets and public-repo hygiene

Treat the repository as public from commit #1, even while private. These rules
cover files and diffs; commits and tags; branch names; PRs and reviews; issues,
Discussions, wikis, and releases; CI logs; and author/committer identities.
Commit identities must use the public GitHub identity, never a work address.

**Never commit:**

- Credentials: tokens, passwords, private/signing keys, OAuth secrets,
  cookies, or JWTs. Rotate immediately if committed; assume compromise.
- `.env*` except value-free `.env.*.example`; ignore `.env.*` and explicitly
  allow only the examples.
- Internal hostnames, IPs, subnets, or URLs; VPN endpoints; private chat links.
- Non-consenting coworker, manager, or customer names.
- Private tracker IDs or internal document links.
- Employer references, identity-leaking paths, or personal information.
- Unscrubbed tool output. Build, test, and tool logs print absolute paths, so
  they carry the local username and directory layout; commit a summary or
  scrub first (`git grep -nE '/(Users|home)/'` finds them).

Before making a private repo public, walk the pre-flip checklist in
[`new-project-checklist.md`](https://github.com/bbirkinbine/agentic-scaffold/blob/main/new-project-checklist.md)
and do not change visibility until it is clean.

## Secrets must not enter the context window either

Tool output enters the transcript. Client policy denies `.env`/`.env.*`,
`*.pem`, and `*.key` reads anywhere in the tree, including example env files.
Never bypass it with `cat`, `env`, `printenv`, sourcing, or echoing credential
variables. The human can paste a value-free example file when needed. If
output could expose a credential, ask the human to run the command outside
the session.

---


# Python code conventions

- **The gate is the convention spec.** `pyproject.toml` configures ruff and
  mypy; what they enforce (type hints on every signature, no bare or blind
  `except`, absolute imports, Google-style docstrings on public symbols) is
  not repeated here. Fix the finding, never the config.
- **Files ≤ 300 lines.** Split aggressively; one concept per file. The
  `python-module-split` skill auto-invokes when a file approaches this.
- **`Any`** requires a comment justifying it.
- **Logging:** follow the project choice in `AGENTS.md` / `pyproject.toml`;
  no `print` for non-CLI diagnostics.

## Test-first

- Runner: pytest, through `.agentic/toolchain.sh test [target]`; a focused
  target is `tests/test_x.py::test_name`.
- Shared fixtures live in `conftest.py` at the repository root and in
  `tests/conftest.py`; the test-first phase may edit those and `tests/`, nothing
  else.
- An expected red is `AttributeError` or `ImportError` on the missing symbol,
  `NotImplementedError` from a stub, or a behavior-level `AssertionError`.
  For a module the approved plan creates, `ModuleNotFoundError` naming that
  planned module is also an expected red, even though pytest reports it at
  collection: it fails for exactly the missing implementation, so do not
  create empty module shells to avoid it. A `SyntaxError`, a fixture error,
  or any other collection error (including an import of a module the plan
  does not create) is not a red; it is a broken test. `mypy` failing on the
  same missing symbol is also expected at this phase.

<!-- agentic-scaffold:standing-rules:end -->

## Project-local migrated rules

This project's own rules, migrated from its former `.claude/rules/`
files on 2026-12-10. They extend the managed standing rules above. Where
the two differ, the managed rule wins, except where a rule below says
otherwise. Known overlaps:

- **Opening a PR:** follow the managed rule (`gh pr create` with
  `--body-file -`, filling the sections of
  `.github/pull_request_template.md`). The `--fill` wording below
  predates the template's Merge danger and Closeout sections; its point
  that stands is "create the PR outright, never `--web`".
- **After the merge:** the managed cleanup applies, plus the sweep of
  every other merged local branch below (Brian, 2026-10-19).

---

# Git workflow

The standing rule: **every change happens on its own branch — never
write feature or fix code on `main`.** Create the branch yourself, as
soon as there is a spec or an issue to work. Do not wait to be asked;
branching is not an optional courtesy step.

## Branch naming

- Work tracked by a GitHub issue → `<issue-number>-<slug>`, e.g.
  `42-add-user-prefs`. Create it with
  `gh issue develop <N> --name <N>-<slug> --checkout`, which links the
  branch to the issue in GitHub's UI. Plain `git switch -c <N>-<slug>`
  also works but loses that linkage.
- Untracked tiny work with no issue — XS fixes, chores, hotfixes →
  `<type>/<slug>`, where `<type>` is one of `feat` `fix` `chore` `docs`
  `refactor`, e.g. `chore/bump-ruff`. Do not invent a fake issue
  number.
- Anything past XS should get a GitHub issue first unless the repo is
  explicitly local-only — issues are the cross-session persistence layer.
  The spec number, the issue number, and the branch number are the same
  number; that shared id ties spec ↔ issue ↔ branch ↔ PR together. In
  local-only mode, use the next local spec number and a branch like
  `spec-NNNN-<slug>`. The number is an identifier, not an execution
  order — gaps in `docs/specs/` are expected (issue numbers are also
  consumed by bugs and questions), and specs ship in whatever order triage
  dictates. See `docs/specs/README.md` → "Numbering".

One branch per spec / unit of work.

## Before the Implement phase

Check `git branch --show-current`. If it returns `main` or `master`,
stop and create the branch first. Two guardrails back this up — the
`no-commit-to-branch` pre-commit hook blocks commits on `main`, and a
SessionStart hook warns when a session opens on `main` — but a guardrail
firing means the branch was created too late. Branch at the right time;
treat the guardrails as a backstop.

## Commits and pushes

Never commit or push on your own. Each commit needs an explicit
"commit" instruction from the human in the current conversation; never
push without being explicitly asked, and never use `--force` without a
direct ask. Workflow: make the change, show `git status` and
`git diff`, then wait.

## Pull requests

Run `/review` before opening the PR, then open it outright (the managed
rule above gives the command) — **create the PR outright, not `--web`**, which
only opens a prefilled form the human then has to submit by hand
(Brian, 2026-08-12). Then take it to a merge-ready state without being
asked:

1. `gh pr checks <N> --watch` — wait for CI to finish rather than
   handing over a PR whose result is unknown.
2. Confirm the PR reports `mergeable: MERGEABLE` and
   `mergeStateStatus: CLEAN`.
3. Hand back the URL with the check results.

**The merge is the human's — never merge yourself.** If CI fails, fix
it on the same branch and re-watch; the handoff point is green, not
"opened".

In GitHub-backed mode, the PR body must contain a closing keyword
line — `Closes #<issue-number>` — so the merge auto-closes the issue.
Closing keywords work in the PR body, not in feature-branch commit
messages. In local-only mode, omit the closing keyword.

## After the human merges

Post-merge housekeeping is part of the loop; do it automatically when
the human reports that a PR was merged. First confirm the PR is actually
`MERGED`, identify its exact head branch, and require a clean worktree.
Then fetch with pruning, switch to `main`, fast-forward it from
`origin/main`, confirm the feature branch is merged into `main`, and
delete the local feature branch with `git branch -d`. If GitHub has not
already removed that PR's exact remote head branch, delete it too. End
by confirming that `main` is clean and aligned with `origin/main`.

The same pass sweeps every other local branch whose PR is already
merged — not just the one the human named (Brian, 2026-10-19). Delete a
branch without asking only when both hold: `gh pr list --head <branch>
--state merged` returns a PR, and `git branch -d` accepts it. "Merged
into `main`" alone is not enough — a branch just created from `main`,
or one never used, passes that check with no PR behind it. List any
such PR-less branch in the report and leave it for the human.

Never discard work, force-delete a branch, or infer that an unmerged or
closed PR is safe to clean up. Stop and report any dirty worktree,
non-fast-forward pull, merge-status mismatch, or branch that Git does
not recognize as merged.

---


# Python code conventions

- **Files ≤ 300 lines.** Split aggressively; one concept per file. The
  `python-module-split` skill auto-invokes when a file approaches this.
- **Type hints required** on every function signature. `Any` requires a
  comment justifying it.
- **No bare `except:`**. Catch specific exceptions or `Exception` with a
  re-raise/log.
- **Docstrings:** Google-style. One-liner for trivial helpers; full
  args/returns/raises for public functions.
- **Imports:** absolute imports inside the package; relative only inside
  `__init__.py`.
- **Logging:** follow the project choice in `AGENTS.md` / `pyproject.toml`.
  `structlog` is a good default for services; stdlib `logging` is fine for
  small libraries and CLIs. Avoid `print` for non-CLI diagnostics.

## Threat model: a personal tool with a trusted archive

- **Judge security findings against untrusted *inputs*, not a hostile
  archive.** Upstream servers, hub metadata, ref names, `.gitmodules`,
  and URLs a user pastes are untrusted; fix findings there in the normal
  loop. Files planted inside the archive by someone with write access to
  it are out of scope (Brian, 2026-08-11 and again 2026-12-10): record
  such findings in TODO.md's Hardening list and keep going. Do not
  launch a security-focused review, or block a checkpoint on a hardening
  decision, unless Brian asks. Broke twice: an August hardening spec,
  and spec 0031's pass 1, where two rounds of tamper-resistance fixes
  and a security re-review displaced the feature.
- **When review rounds on one heuristic trade misses for false
  positives, propose a scope cut, not another round.** Ask what the
  heuristic protects in this personal tool and whether the feature
  needs that input at all; a deferred flag costs nothing, a no-override
  heuristic over text the user cannot edit costs every pairing it
  wrongly blocks. Broke on spec 0033 (Brian, 2026-12-11): three rounds
  of secret-scanner fixes for `--patch`/`--copy` until Brian asked what
  they had to do with the goal; no real pairing needed either flag.

## Asserting on CLI output in tests

- **`click.unstyle()` the output before any substring assert on CLI
  output** (help screens, usage errors, anything rich renders). rich
  emits ANSI style codes when it detects a color-capable environment —
  GitHub Actions qualifies, local pytest does not — so a plain
  substring assert passes locally and fails only in CI. Bitten twice
  (spec 0005 `--all` rejection test; the `-h` help tests): the codes
  land mid-substring and split the text being asserted.
- Reproduce the CI rendering locally with
  `FORCE_COLOR=1 GITHUB_ACTIONS=true TERM=xterm-256color uv run pytest ...`
  before pushing a fix.
- **Never *count* lines through the shared `combined_output` helper.**
  It returns `result.output + result.stderr`, and this click version
  already folds stderr into `result.output` — so every stderr line
  appears twice. Substring asserts (`x in out`) are unaffected, which is
  why the helper is safe everywhere else and the trap is invisible until
  someone asserts `len(matches) == 1`. Count on
  `click.unstyle(result.output)` alone. Cost an implementation round on
  spec 0017: a note printed once looked like it printed twice, and
  "fixing" the product would have moved a diagnostic off stderr for no
  reason. Verify a suspected double-print by invoking the CLI directly
  and printing `result.output` and `result.stderr` separately before
  changing any product code.

## Platform-conditional APIs

- **Reach a platform-only API through `getattr`, never a direct
  attribute reference.** `mypy` type-checks against the platform it
  runs on, so `os.chflags(...)` and `st.st_flags` pass locally on macOS
  and fail CI on Linux with `Module has no attribute`. Bind once at
  module scope (`_chflags = getattr(os, "chflags", None)`) and let every
  caller degrade to a no-op where the mechanism is absent. Bitten by
  spec 0017's BSD file-flag handling — the local gate was green and the
  PR's first CI run was red.
- Reproduce CI's view before pushing: `uv run mypy --platform linux src/`.
  Cheaper than a round trip through Actions.
- Note the related coverage gap: tests guarded by
  `skipif(not hasattr(os, "chflags"))` do not run on Linux CI at all, so
  a platform-only code path can be type-clean and completely unexercised
  there. Say so in the test module rather than letting a green CI imply
  coverage it does not have.

## External-reference provenance (implement phase)

Any value or claim whose correctness depends on matching an external
authority — listed in the spec's `## External references` section — must
be populated by `WebFetch` in-session with the source URL + retrieval
date + license pinned in a header comment near where the value is
defined. Reconstructing such values from training is the fabrication
failure the spec template warns against — if the source isn't fetchable,
the spec's provenance is wrong; fix the spec, not the code.

Copyleft-licensed sources (GPL/AGPL/LGPL) are consult-only in a
permissive repo: do not copy their content verbatim and do not check the
project into `vendor/`. See `docs/specs/README.md` `## External
references` for the categories this covers and the license
compatibility rules.
