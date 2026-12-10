# 0005 — Agent-First Command Contract

**Status:** accepted
**Last updated:** 2026-12-10 (accepted by Brian)

> **Scope note.** This ADR binds every command introduced from here on,
> starting with the engine-source subsystem of
> [ADR 0004](0004-engine-source-preservation.md). Existing commands adopt it
> when the queued `--json` work (TODO.md) lands for each; until then
> their output is unchanged. `discover` stays human-interactive by
> design.

## Context

The tool was built for a human at a terminal: numbered pick lists,
windowed frames, y/N confirmations, prose result lines. In practice the
owner now drives it through an AI agent ("grab this model to the NAS
and set it up for my engine"), and the engine-source work of ADR 0004
will be driven the same way: an agent on an inference host declaring
the engine repos a model runs on, syncing sources, recording pairings,
and reading back what is missing.
The human is the secondary user, reading what the agent reports.

What an agent needs, measured against what the tool offers today:

- **Results as data.** Every result is prose. An agent that wants the
  model directory, the files reused, or the deferred-file follow-up
  command (spec 0029) scrapes text the tool never promised to keep
  stable.
- **Stops as data.** Exit codes already name fault domains (0-5, 130),
  which is the strongest agent affordance the tool has. But the
  recovery command a stop prints (specs 0007, 0020, 0029) is a shell
  string inside prose; the agent must find it and then re-parse the
  quoting.
- **No questions.** Prompts are a dead end without a terminal. The
  tool already refuses rather than guesses when stdin is not
  interactive (exit 2 naming the bypass flag), so this is a posture to
  extend, not to invent.
- **Inputs it can check before submitting.** A pairing (ADR 0004)
  names a model, an engine repo, a commit, and an optional patch;
  later records will be larger. Expressed as files, they need a schema
  the agent can validate against.
- **A way to learn the tool.** The agent learns from `--help` and
  `docs/cli.md`. The `hf` CLI ships an agent skill generated from its
  own command tree and a `--format human|agent|json|quiet` option on
  every command.

Forces against:

- **Machine output is a public API.** Once an agent depends on a field
  name, renaming it breaks that agent. Every field becomes costly to
  change.
- **Two renderings can drift.** If the human text and the JSON are
  produced separately, they will disagree, and the tests must pin both.
- **The human still reads the result.** Agent-first must not mean the
  human output gets worse; the owner reads what went wrong when the
  agent reports it.

## Decision

We will design every new command for an agent caller first, under one
output and input contract, with human text rendered from the same data.

**1. No prompts.** New commands never ask. An action that needs consent
takes an explicit flag; without it the command refuses at exit 2 and
names the flag.

**2. `--json` from the first version.** With `--json`, a command writes
exactly one JSON document to stdout and nothing else: no ANSI, no
progress, no log lines. Diagnostics and progress go to stderr; under
`--json` they are JSON lines (one object per line) so an agent can
follow a long sync without parsing prose. Exit codes are identical with
and without the flag. One `--json` flag settles the question TODO.md
left open about copying `hf`'s four-way `--format`: an agent mode
distinct from JSON has no use case here, and each mode is a surface to
test.

**3. One envelope.**

```json
{
  "schema": "llm-preserver.<command>/1",
  "ok": false,
  "exit_code": 2,
  "fault_domain": "user-input",
  "message": "one-line summary, same text the human sees",
  "data": { },
  "next": [
    {"argv": ["llm-preserver", "sources", "sync"],
     "shell": "llm-preserver sources sync",
     "why": "two commits in the record are not in sources/"}
  ]
}
```

`next` carries every recovery or follow-up command as an argv array,
which an agent executes without re-quoting, plus the shell rendering
for a human to paste. The fault-domain names map one-to-one onto the
existing exit-code table.

**4. One model, two renderers.** Each command builds a single result
object; the human text and the JSON are both rendered from it. The
human output keeps its current style and stays the default.

**5. `--plan` on every command that writes.** A dry run returns the
same envelope with what would happen, so an agent can gate an action
on its plan before committing bytes.

**6. Idempotent by default.** Re-running a command with the same input
is safe. "Already done" is `ok: true` with data saying so, never an
error.

**7. Structured input as files with a published schema.** Inputs too
large for flags (a pairing, a provenance record) are JSON files. The tool prints each
input's JSON Schema (`llm-preserver schema <name>`, generated from the
Pydantic model) so an agent validates before it submits.

**8. Data rules.** Full identifiers only: 40-hex SHAs, full repo URLs,
absolute paths. Sizes in integer bytes. Timestamps ISO-8601 UTC. Enums
as fixed lowercase strings. Adding a field keeps the schema version;
removing, renaming, or changing a field's meaning bumps it.

**9. Never a secret.** No output, in either rendering, contains a
credential, an environment dump, or a URL with userinfo.

**10. The tool describes itself.** An agent skill teaching the safe
forms (`--plan` first, `--json`, which exit codes need the human) is
generated from the command tree, with a test that every command and
flag it names exists. Its exact shape is the queued agent-skill item's
spec.

## Consequences

Easier:

- An agent drives the engine-source subsystem end to end without
  scraping text: add sources, record pairings, read back the missing
  pieces as a list, run the `next` command, check again.
- Recovery commands stop being a quoting hazard. The argv form removes
  the scrub-then-quote path from the agent's side.
- A human reading an agent's report sees the same `message` the
  terminal would have shown.

Harder:

- **Every JSON field is a compatibility promise.** Tests must pin field
  names and the envelope, and renames need a schema bump.
- **More to build per command.** A result object, two renderers,
  `--plan`, and schema tests are the minimum for each new command.
- **Retrofit cost for existing commands.** `verify`, `status`, `pull`,
  and `pull --plan` each need their result restructured into a single
  object before they can emit the envelope; that work is already queued
  and now has a fixed target shape.
- **stderr carries more weight.** Under `--json`, progress and warnings
  move to stderr as JSON lines; a caller that ignores stderr loses
  warnings it would have seen in prose.

## Alternatives considered

- **`--format human|agent|json|quiet` on every command (the `hf`
  approach).** More modes than any caller here needs; each is a surface
  to test. One `--json` flag covers the agent, and the human default
  covers the person.
- **Leave output as prose and document it as stable.** Prose cannot be
  extended without breaking a scraper, and recovery commands inside
  prose keep the quoting hazard.
- **Make agent mode the default and human text opt-in.** Breaks every
  existing script and the human workflow for no gain; the flag costs an
  agent nothing.
