# Specs

Short design docs for non-trivial features. Read these before implementing
or reviewing.

> **Specs vs ADRs.** A spec captures *what* a unit of work delivers, and
> is numbered by its issue. An **architecture decision record** captures
> a cross-cutting *technical* decision that several features inherit and
> that is costly to reverse — numbered independently under `docs/adr/`
> (see `docs/adr/README.md`). When a feature spec's approach hinges on
> such a decision, link to the ADR instead of re-arguing it. (`docs/adr/`
> and `/adr` install with `--python-core` and `--full`, not `--minimal`.)

## Status

The single place to see, at a glance, where every spec stands. The list
below is generated from each spec's `**Status:**` field and refreshed
automatically whenever a spec is created or its status changes — the
`specs-status.sh` PostToolUse hook regenerates the block between the
markers. **Shipped, abandoned, and superseded specs render struck
through** (the work is closed); evergreen, draft, shipping, and paused
specs render live. A `(blocked)` tag means the spec lists a `Depends on:`
that has not shipped yet.

Don't hand-edit between the markers — edits there are overwritten on the
next spec change. To change what shows, edit the spec's `**Status:**`
line; the source of truth is the spec file, this is a rendered cache. Run
`/specs-status` for the same view in chat (it also forces a refresh).

<!-- specs-status:start -->
<!-- Generated block — do not edit by hand; the specs-status hook overwrites it. Source of truth is each spec's **Status:** field. -->
- [0000 — llm-preserver (product spec)](0000-product.md)  (evergreen)
- [0016 — Artifact Classification And Lineage](0016-artifact-classification-and-lineage.md)  (draft)
- [0030 — Pin the Xet client, record transports, retry over HTTP after a mismatch](0030-xet-integrity-fallback.md)  (draft)
- ~~[0001 — Archive init and model-record manifest](0001-archive-init-and-manifest.md)~~  (shipped)
- ~~[0003 — Selective Pull](0003-selective-pull.md)~~  (shipped)
- ~~[0004 — Full Snapshot](0004-full-snapshot.md)~~  (shipped)
- ~~[0005 — Companion Advisory And Pull Plan](0005-companion-advisory-and-pull-plan.md)~~  (shipped)
- ~~[0006 — Guided Discovery](0006-guided-discovery.md)~~  (shipped)
- ~~[0007 — Resume Command Hint](0007-resume-command-hint.md)~~  (shipped)
- ~~[0008 — Hf Logging](0008-hf-logging.md)~~  (shipped)
- ~~[0009 — Verify](0009-verify.md)~~  (shipped)
- ~~[0010 — Managed remove](0010-managed-remove.md)~~  (shipped)
- ~~[0011 — Clean error on an invalid repo id](0011-clean-error-invalid-repo-id.md)~~  (shipped)
- ~~[0012 — Staging leftover detection](0012-staging-leftovers.md)~~  (shipped)
- ~~[0013 — Ollama Match](0013-ollama-match.md)~~  (shipped (PR #22))
- ~~[0014 — Skip Prompt Already Archived](0014-skip-prompt-already-archived.md)~~  (shipped (PR #23))
- ~~[0015 — Discover paging windows and stable pick numbers](0015-discover-paging-windows.md)~~  (shipped (PR #25)) — depends on 0006
- ~~[0017 — Per-Repo Model Directories](0017-per-repo-model-directories.md)~~  (shipped)
- ~~[0018 — Pull File Listing Window](0018-pull-file-listing-window.md)~~  (shipped (PR #31)) — depends on 0015
- ~~[0019 — Pull Staging Cleanup](0019-pull-staging-cleanup.md)~~  (shipped (PR #33))
- ~~[0020 — Planning Stop Recovery Command](0020-planning-stop-recovery-command.md)~~  (shipped (PR #36))
- ~~[0021 — Quit At Pull Prompts](0021-quit-at-pull-prompts.md)~~  (shipped (PR #39))
- ~~[0022 — Hugging Face Client Compatibility](0022-hf-client-compatibility.md)~~  (shipped (PR #40))
- ~~[0023 — Archive Status In File Listings](0023-archive-status-listing.md)~~  (shipped (PR #44)) — depends on 0018, 0021
- ~~[0024 — Hugging Face Revision Support](0024-hf-revision-support.md)~~  (shipped (PR #59))
- ~~[0025 — Same-Repo Pull Guard](0025-same-repo-pull-guard.md)~~  (shipped (PR #60))
- ~~[0026 — Pull Progress](0026-pull-progress.md)~~  (shipped (PR #74))
- [0002 — Runtime views](0002-runtime-views.md)  (paused) — depends on 0001
- [0027 — Replace Changed Files](0027-replace-changed-files.md)  (shipping (PR #79; live check owed))
- [0028 — Pull Max Rate](0028-pull-max-rate.md)  (shipping (PR #80; live check on a real model owed))
- [0029 — Capped pulls defer over-limit files](0029-max-rate-defer-oversize.md)  (shipping (PR #81; live `--plan` on the Hy4 repo owed))
<!-- specs-status:end -->

## Numbering

`NNNN-<kebab-name>.md`, zero-padded to four digits. In the default
GitHub-backed workflow, `NNNN` is the GitHub issue number for the work —
the same number names the branch (see `.claude/rules/git-workflow.md`),
so issue ↔ spec ↔ branch ↔ PR all share one identifier. Create the issue
first, then the spec. Once a number is assigned it never changes, even if
the spec is later superseded.

### Local-only mode

For repos that do not use GitHub issues, skip the issue lookup and number
specs from the highest existing 4-digit prefix in `docs/specs/` + 1. Use
`spec-NNNN-<slug>` or `<type>/<slug>` for branches, and omit PR closing
keywords. Document the choice in `CLAUDE.md` so `/spec` does not stop to
ask for an issue. Never reuse a number in either mode.

Two consequences, both intentional:

- **Gaps are normal.** Issue numbers are also consumed by bug reports
  and questions, so `docs/specs/` will skip numbers. A gap is not a
  missing spec.
- **The number is an identifier, not an execution order.** Specs ship
  in whatever order priorities and dependencies dictate — 0003, then
  0004, then 0002 is fine. Ordering lives in issue triage (labels,
  milestones) and in the `**Depends on:**` field below, never in the
  filename.

`0000` is reserved for the product spec (see below) and is never an
issue number.

## Status header convention

Top of every spec:

```markdown
# NNNN — <Title>

**Status:** draft | shipping | shipped [(PR #N)] | paused | abandoned | superseded-by-NNNN | evergreen
**Last updated:** YYYY-MM-DD
**Depends on:** NNNN, NNNN
```

The `**Status:**` field is load-bearing — it drives the `## Status`
dashboard at the top of this file (regenerated by the `specs-status.sh`
hook on every spec change) and the `/specs-status` chat table. Keep it
current; a spec stuck on `draft` six months after the work shipped is the
noise this convention exists to prevent. Editing this one line is what
flips the spec to struck-through in the dashboard, so it stays honest
about what has actually shipped.

`shipped` may optionally record the landing pull request as
`shipped (PR #N)`. The dashboard treats both forms as the same status
for ordering, strike-through rendering, dependency checks, and summary
counts.

`**Depends on:**` is optional — list the spec numbers that must ship
before this one can start. The dashboard and `/specs-status` both surface
it with a `(blocked)` tag while any listed dependency hasn't shipped, so
blocked work is visible without opening each file. This field, not the
filename, is where ordering lives.

Status vocabulary:

- `draft` — written but not yet acted on. Planner / test-first haven't run.
- `shipping` — currently being implemented. The spec is in flight.
- `shipped` or `shipped (PR #N)` — merged. The feature is in the
  codebase; use the suffix when preserving the landing PR is useful.
- `paused` — deliberately set down. Will resume; not abandoned. Note in the spec why.
- `abandoned` — decided not to build. Spec stays as a design log of "we considered this and skipped." Note why in the spec.
- `superseded-by-NNNN` — replaced by a newer spec. Link to the successor.
- `evergreen` — reserved for `0000-product.md` (see below). Revised in
  place as direction changes; never ships, never closes.

## Minimum spec shape

A spec doesn't need to be long. The minimum is:

```markdown
# NNNN — <Title>

**Status:** draft
**Last updated:** YYYY-MM-DD

## Goal

<One paragraph: what we're building and why.>

## Success criteria

- <Verifiable, behavior-level. Not "code is clean", but "GET /foo returns 200 with {bar} when X.">

<For a feature whose product contains an LLM/AI surface — and only then —
phrase the quality bar as an **eval threshold** so `/eval`'s pass/fail is
mechanical ("≥90% of cases score ≥4/5 on faithfulness"), not a one-off
demo. Deterministic features need no eval line; see
[`../evals.md`](../evals.md).>

## Non-goals

- <Things we're explicitly NOT doing in this spec. Prevents scope creep at plan time.>

## External references

<Where any value or claim in this spec gets its correctness from when
that correctness depends on matching an outside authority. Examples
worth screening (not exhaustive): constant tables and lookups,
algorithm constants (CRC polynomials, hash IVs, S-boxes, curve
parameters), API contracts (endpoint paths, field names, status
codes), file-format markers and struct offsets, grammars and regexes
purporting to implement a documented format, library signatures,
test vectors / known-answer tests, and cited section numbers
("per RFC 7231 §6.4"). The rule is about claimed provenance, not the
data shape — if the spec or implementation will *cite* an outside
source for correctness, it gets declared here.

Required — "None" is a valid answer, but the question must be
answered. Pick the case that applies:

- **Authoritative source.** Name the source and pin a URL + retrieval
  date + the source's license (e.g., "GS1 Manufacturer ID registry,
  https://… , retrieved YYYY-MM-DD, license: public registry / CC-BY
  / MIT / GPL-3.0 / unclear"). Implementation MUST `WebFetch` this URL
  in-session rather than reconstructing values from training data.
  Tests MUST include at least one fixture from an *independent*
  source — a second URL, a permissively-licensed reference
  implementation in `vendor/`, or a hand-decoded byte trace. Fixtures
  derived from the same assumptions the implementation makes
  round-trip noise, not correctness.

  **License compatibility is part of the source decision, not a
  follow-up.** This repo defaults to a permissive license (MIT-style).
  When the candidate source is:

  - Permissive (MIT, BSD, Apache-2.0, CC0, public domain, or an
    official registry page with no per-page license) → copy values
    with attribution.
  - Copyleft (GPL, AGPL, LGPL with strings) → **consult-only**.
    Read it in a browser to verify your independently-derived values;
    do **not** copy the table verbatim and do **not** check the
    project into `vendor/` — vendoring infects the repo even without
    copying. If it's the only source, treat that as a spec-level
    decision: pick a different source, accept the license change, or
    downgrade provenance to "Empirical" / "None — original" with the
    correspondingly smaller claim.
  - Unclear or absent license → treat as all-rights-reserved. "No
    LICENSE file" is not "permissive by default."
- **Empirical.** No published authority, but observable reference
  behavior exists. Capture fixtures from real systems and note their
  provenance ("decoded from N device dumps captured YYYY-MM-DD from
  <system>"). The implementation is documented as empirical, not
  specified.
- **None — original.** No external authority, no reference behavior.
  The spec *is* the source. State this explicitly so the reviewer
  knows not to expect cited values to match an outside registry, and
  so downstream consumers know this is a proposal rather than
  documentation of an existing standard.

Fabricating a source — citing a registry, RFC, or vendor table the
spec and implementation never actually fetched — is the failure this
section exists to prevent. If no source has been found, say so; do
not invent one. The agent should push back at spec time rather than
invent provenance at implementation time.>

## Sketch

<Optional: a few sentences on the approach. The planner subagent
expands this into a file-by-file plan; you don't need to pre-resolve
implementation details here.>
```

For larger features, add: dependencies, schema changes, migration plan,
test strategy, open questions. Keep it reviewable in < 10 minutes.

## Optional sections

These sit alongside the minimum shape above. Skip them on single-session
features.

### `## Phase handoff`

For features that span multiple sessions. At each phase boundary, append
a handoff block before running `/clear`:

```markdown
## Phase handoff

**As of:** YYYY-MM-DD, after `/plan`
**State:** <one paragraph: where we are, what the last phase produced.>
**Next phase:** `/test-first`
**Entry conditions:** <what the fresh session needs to do first. e.g.
"read docs/specs/NNNN-foo.md and src/foo/__init__.py before invoking
the test-first subagent.">
```

Each handoff block stacks below the previous one — keep them in order,
don't overwrite. The fresh session reads the most recent block to know
where to pick up. See `WORKFLOW.md` "Phase handoff" for the why.

### `## Implementation Notes`

Appended **after** merge. Captures decisions that surfaced during
implementation but weren't in the original spec — a library swap, an
edge case the planner didn't anticipate, a refactor that broke a
pattern. Lightweight; one bullet per decision. The spec stays a design
log, not a living document, but this section keeps the design log
honest about what shipped.

```markdown
## Implementation Notes

- Swapped `httpx.AsyncClient` for `httpx.Client` — async wasn't load-bearing
  for this feature and the sync path keeps the call site simpler.
- Pagination cursor format diverged from the spec's `?page=N` to
  `?after=<id>` after discovering the upstream API requires cursor-based
  paging. See PR #42.
```

If a decision was load-bearing enough to redo the original spec, do
that instead — `Status: superseded-by-NNNN` and a new spec. This
section is for the small stuff.

## The product spec — `0000-product.md`

Feature specs answer "what is this unit of work?"; the product spec
answers "what is this product?" — the job a PRD does on a team. One
file, reserved number `0000`, covering:

- **Problem** — the user pain this product exists to remove, and for
  whom. (Who it is *not* for is as load-bearing as who it is.)
- **Success metrics** — how you'd know the product is working, at the
  product level. Behavior in the world, not "tests pass."
- **Kill criteria** — what would make this product not worth
  continuing. Named up front, it is a decision; discovered later, it
  is a sunk cost.
- **Product non-goals** — directions deliberately not pursued, so
  feature specs don't relitigate them one at a time.
- **Constraints and assumptions** — platform, licensing, budget,
  "solo-maintained"; the facts a planner must not design against.
- **Roadmap pointers** — links to the feature specs and open issues
  that currently serve the direction. A list of links, not a plan;
  the issues stay the backlog.

Don't write it from a blank template — run `/product-spec`, which
interviews you (seven questions, one at a time) and writes the file
from your answers. Re-run it later to refresh a stale product spec;
it asks only about the gaps.

Differences from a feature spec: no issue, no branch, no
implementation, status `evergreen`. It is the one spec that is a
living document — revise it in place when direction changes (the
design-log record of *why* lives in the feature specs and their
issues). Feature specs link up to it instead of restating product
rationale; when a feature's `## Goal` is hard to justify in one
paragraph, that's usually a sign the product spec needs a line, not
the feature spec a longer preamble.

Optional on day one — a README purpose paragraph covers a small
project. Write it when the backlog grows past what one person holds in
their head, or before handing an agent a multi-spec autonomous run.

## Specs sit under the constitution

`CLAUDE.md` and `.claude/rules/` are this project's constitution — the
enduring principles every spec inherits: conventions, don't-touch
zones, hygiene rules, the loop itself. A spec never needs to restate
them, and the planner and reviewers treat them as non-negotiable. If a
feature requires violating one (touching a don't-touch path, breaking a
convention), the spec must say so explicitly in `## Goal` or a dedicated
note — an undeclared violation is a finding at review time, not a
judgment call.

## How specs interact with the agentic loop

The loop, phase by phase:

1. **You write the spec.** ~5 minutes. One paragraph minimum.
   `/scope-check` before (ambiguous goals) and `/clarify` after the
   draft (real unknowns) are the optional sharpening passes.
2. **`planner` subagent reads the spec** + relevant code, produces a markdown plan with files-to-touch and ordering.
3. **`test-first` subagent reads the spec** + the plan, writes failing pytest tests. `/analyze` here cross-checks that every success criterion has a covering test — the cheap moment to find a hole.
4. Main session implements the minimum code to pass the tests.
5. **`reviewer` subagent reads the spec + the diff**, produces review notes before commit.

The spec is the artifact every other phase refers back to. If it changes
mid-flight, update the file before continuing — don't carry an updated
intent only in the chat session.
