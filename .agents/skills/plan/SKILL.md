---
name: plan
description: Invoke the planner subagent against a spec. Read-only — produces a markdown plan, never writes code.
---

In these shared instructions, `$ARGUMENTS` means the arguments supplied with this skill invocation. Any `/<name>` cross-reference names another workflow: invoke `$<name>` in Codex or the matching `/<name>` prompt (or `/skill:<name>`) in Pi.


Invoke the `planner` subagent.

Spec selection:

- Resolve the active spec using `AGENTS.md` → **Shared workflow protocols** →
  **Active-spec resolution**: explicit spec path, then branch-number match,
  then the unique `shipping` spec. Ambiguity stops; never guess from the
  highest spec number.

The planner is read-only. It reads the spec, surveys the codebase, and produces a markdown plan covering: a read-back of the spec, files-to-touch, order-of-operations, risks / open questions, and out-of-scope. The plan should be reviewable in under five minutes.

Start a new planner with no inherited conversation history; do not reuse a
planner that has seen the drafting conversation or an earlier plan. In Pi,
pass `context: "fresh"` to `subagent`. Do not rely on the planner role's
`defaultContext: fresh`: a user-level `defaultSubagentContext` can override it.
In Codex, set `fork_turns="none"` when spawning it (or
`fork_context=false` on versions whose spawn tool exposes that option). Do not
rely on the spawn default. If the client cannot start a fresh planner, stop and
report that limitation.

Pass the planner the spec path, not a summary of the conversation. Its
read-back tests whether the spec stands on its own, and a summary from the
session that wrote the spec carries the assumptions the read-back is meant to
expose.

Surface the planner's output verbatim. Do NOT proceed to test-writing or
implementation. The human reviews and approves the plan before the next phase.
End with a checkpoint report (`AGENTS.md` → **Shared workflow protocols** →
**Checkpoint report**) whose continue line names both paths: on approval the
plan is recorded and the run autodrives to a clean review, stopping on
`[ask-user]`; a human who will be away and wants those decisions answered and
logged on their behalf runs `/unattended start` (if installed) after approving,
before test-first. Approving local delegation does not imply unattended
consent.

Approval is a durable state transition, not a chat-only acknowledgment. The
orchestrator — not the read-only planner — handles the human's review and
approval in this order, before `/test-first`, compaction, a client switch, or
a phase handoff:

1. Fold the human's confirmations and corrections to the read-back and its
   gaps into the spec sections they affect (`## Goal`, `## Success criteria`,
   `## Non-goals`). The spec, not only the plan, has to carry the answers,
   because `/test-first` and the reviewers judge against the spec.
2. Compare the proposed plan with the corrected spec, including its read-back,
   assumptions, and planned behavior. If a correction invalidates any part of
   the plan, show the spec diff, rerun `/plan` against the updated spec, and
   obtain approval for the replacement. This applies even when the files to
   touch do not change. Do not record the invalidated plan as approved or
   advance to `shipping` or `/test-first` on its approval.
3. Once the human has approved a plan consistent with the updated spec,
   append it verbatim to the active spec under
   `## Approved implementation plan`, using the section shape in
   `docs/specs/README.md`. Replace an earlier proposed/approved plan only when
   the human explicitly approved the replacement; retain the prior approval
   in the spec's history or note why it changed.
4. Change `**Status:** draft` to `**Status:** shipping` and update
   `**Last updated:**`.
5. Show the resulting spec diff, then continue to `/test-first` (or write the
   documented phase handoff before switching sessions; or run
   `/unattended start` first when the human chose it).

If the plan contains `[DECISION NEEDED]`, it is not approvable yet. Resolve the
decision in the spec or an ADR, rerun `/plan`, and obtain approval for the
replacement.
