# Using llm-preserver through an AI agent

`llm-preserver` is built to be run by a coding or terminal agent
(Claude Code, Codex, or similar) while a human approves the few steps
that matter. This page is the whole guide for that: what to tell the
agent, which commands it may run alone, and how it reads results.

## In short

- **Preview first.** `pull`, `sources`, `pair`, and `admit` take
  `--plan`, which reports what would happen and changes nothing.
- **No hangs.** A prompt that stdin cannot answer exits 2 and names
  the flag that skips it.
- **One meaning per exit code.** 0 success, 2 fix the command, 3 local
  problem, 4 retry later, 5 stop and report. The table is
  [below](#exit-codes).
- **JSON where it helps.** `status`, `show`, `verify`, `sources`, `pair`,
  and `admit` take `--json` and print one object whose `next` field lists the follow-up commands.
- **The human approves two things:** the `pull --plan` output before a
  pull, and the `remove` preview before a delete.

The archive is data you may not be able to download again, so the
rules below are strict about deletion. Command details are in
[`cli.md`](cli.md).

## Setup

1. Install the command on your PATH (see
   [the README](../README.md#install-the-command-on-your-path)), so the agent can run
   `llm-preserver` from any directory.
2. Set the archive once, in the shell profile the agent's shell reads:

   ```bash
   export LLM_PRESERVER_ARCHIVE=~/models
   ```

   Every command's trailing archive path then becomes optional. An
   explicit path still wins.
3. For gated or private Hugging Face repos, run `hf auth login`
   yourself. The tool takes no token flags and never stores or logs
   the token; the agent never needs to see it.
4. Point the agent at [`cli.md`](cli.md) and this page, or paste the
   instruction block below into its instructions file or the start of
   the session.

## Instruction block

Copy this into the agent's instructions (for example a project
`AGENTS.md` or `CLAUDE.md` in the directory you run the agent from):

```text
You operate llm-preserver, a CLI that archives local LLMs for
long-term offline use. It does not run or serve models; to use an
archived model, copy or link its files out of the archive. The archive path is in $LLM_PRESERVER_ARCHIVE;
omit the trailing path argument. The reference is
https://github.com/bbirkinbine/llm-preserver/blob/main/docs/cli.md.
Check `llm-preserver <command> --help` for exact flag names before
using a flag you have not used yet.

Rules:
1. Never delete, move, rename, chmod, or edit anything inside the
   archive by hand. The only deletion path is `llm-preserver remove`.
   Run it first without --yes: with no terminal it prints the full
   preview, exits 2, and deletes nothing. Show me that preview. Re-run
   with --yes only after I approve that exact preview. If it refuses
   because a pairing leaves out a shard, show me that message and the
   pairing's note. Add --allow-partly-paired only after I approve it.
2. Pull only exact repo ids I have chosen. `discover <query>` is
   interactive; do not drive it. You may suggest repo ids; I pick.
3. Before any pull, run the same command with --plan. Show me the
   file list, the "total to download" line, the disk preflight line,
   and every advisory and "would ask:" line. Wait for my go-ahead.
4. Run a real pull as:
     llm-preserver pull <repo> --include '<pattern>' --yes --progress
   (or --whole-repo instead of --include). Never pipe answers into a
   prompt. If the network link is shared, add --max-rate <rate>, for
   example --max-rate 20M.
5. After every pull, run `llm-preserver verify --repo <repo> --json` and
   report its message, its exit code, and any shard set whose state is
   not "complete", with the pairing and note in its `named_by`. Do not
   pull missing shards unless I ask: the gap may be meant.
6. For status, show, verify, sources, pair, and admit, pass --json, and run --plan first on
   any of them that takes it. Read the one JSON object on stdout;
   stderr carries progress. The envelope's `next` lists follow-up or
   recovery commands: run an entry's `argv` as given, without
   re-quoting, only when it is the step the task calls for, and say
   which one you ran.
7. Branch on the exit code, not on prose: 0 success; 1 archive or
   usage (on "upgrade llm-preserver", stop and tell me); 2 fix the
   invocation; 3 local environment; 4 hub or git server, retry later;
   5 integrity, stop and report, never retry or repair; 130/129/143
   interrupted.
8. Never print, echo, or log credentials (HF_TOKEN, the Hugging Face
   token file). For a gated repo, ask me to run `hf auth login`.
9. Do not run `migrate` unless I ask.
```

## Example task prompts

**Archive a quant and verify it.**

```text
Archive the Q4_K_M quant from unsloth/Qwen3-4B-GGUF. Plan it first
and show me the files and total size. After I say go, pull it with
progress, then verify that repo and report the result.
```

The agent runs `pull unsloth/Qwen3-4B-GGUF --include '*Q4_K_M*'
--plan`, waits, runs the same command with `--yes --progress` in place
of `--plan`, then `verify --repo unsloth/Qwen3-4B-GGUF`.

**Keep an engine's source, then record and test a pairing.**

```text
Keep llama.cpp's source in the archive:
https://github.com/ggml-org/llama.cpp. I ran
gguf/Qwen3-4B-Q4_K_M.gguf from unsloth/Qwen3-4B-GGUF with
llama-server built at commit <40-hex-sha>; the launch line is in
./launch.txt. Record that pairing (plan first), then run pair test
with ./test.sh, prompt 'The capital of France is', expecting 'Paris'.
Use --json throughout and report the pairing id, its state, and the
test outcome.
```

The agent runs `sources add <url> --json` (it fetches every branch
and tag, so the commit is present unless it is newer than the fetch),
then `pair add unsloth/Qwen3-4B-GGUF --engine <url> --commit <sha>
--file gguf/Qwen3-4B-Q4_K_M.gguf:primary --launch-file ./launch.txt
--plan --json`. If the plan's `advisories` say shards are left out, it
asks you whether that is meant and puts the reason in `--note`, because
a recorded pairing cannot be changed. Then it runs the same without
`--plan`, then `pair test unsloth/Qwen3-4B-GGUF/<pairing-id>
--script ./test.sh --prompt ... --expect-contains Paris --json`. `pair test` needs Linux with `bwrap`;
elsewhere it exits 3 and runs nothing. A pass moves the pairing from
`recorded` to `proven`. The test script contract is in
[`cli.md` → pair test](cli.md#pair-test).

**Admit a quant you made, with its recipe.**

```text
I quantized acme/tiny-chat's archived F16 GGUF to Q4_K_M with
llama-quantize built from llama.cpp commit <40-hex-sha>. The output is
./tiny-chat-Q4_K_M.gguf, the exact command is in ./quantize.sh, and it
used ./imatrix.dat. Admit it as @acme/tiny-chat-q4, keeping a copy of
the imatrix. Plan first with --json and show me any problems. Then
admit it, verify it, and report the version number.
```

The agent runs `admit @acme/tiny-chat-q4 --output
./tiny-chat-Q4_K_M.gguf:gguf/tiny-chat-Q4_K_M.gguf --input
acme/tiny-chat/gguf/tiny-chat-F16.gguf --tool
https://github.com/ggml-org/llama.cpp@<sha> --command-file
./quantize.sh --store-aux ./imatrix.dat --plan --json`, then the same
without `--plan`, then `verify --repo @acme/tiny-chat-q4`. The tool
URL must already be a declared source (`sources add`) with that
commit fetched; otherwise the plan lists it as an input problem at
exit 2. A refusal lists every problem at once in `data.problems`.

## Commands at a glance

"Unattended" means safe for the agent to run without asking you
first, given the rules above. A command with no prompt never waits for
input; the last column names the flag that skips each prompt for a
command that has one.

| Command | Changes the archive | Unattended | `--json` | `--plan` | Prompts, and the non-interactive form |
| --- | --- | --- | --- | --- | --- |
| `init` | creates the skeleton; idempotent | yes | no | no | none |
| `discover <query>` | through the pull it hands off to | no: interactive only | no | yes (the final pull) | every step is a numbered pick; no bypass. Use `pull` with an exact id |
| `pull` | adds files | after you approve its `--plan` | no | yes | file listing: `--include` or `--whole-repo`; size confirmation: `--yes`; "selection covers every weight file" (several quants in one repo): no flag, narrow `--include` or use `--whole-repo` |
| `status`, `show` | no | yes | yes | no | none |
| `verify` | rewrites only the regenerable `manifest-sha256.txt`; `--quick` and `--staging` write nothing | yes | yes | no | none |
| `remove` | deletes | no: only after you approve its preview | no | no | the delete confirmation: `--yes`. Without `--yes` and with no terminal it prints the preview and exits 2. A shard a pairing leaves out is refused before the preview, `--yes` or not: `--allow-partly-paired`, only after you approve it |
| `migrate` | moves model directories | no | no | yes | the confirmation: `--yes` |
| `sources add`, `sync`, `pin` | adds repos, refs, pins | yes | yes | yes | none |
| `sources list` | no | yes | yes | no | none |
| `pair add` | writes an immutable pairing | yes | yes | yes | none |
| `pair list` | no | yes | yes | no | none |
| `pair test` | writes one result file | yes (Linux with `bwrap`) | yes | yes | none |
| `admit` | writes an immutable version | yes, after `--plan` | yes | yes | none |

When a prompt cannot be answered because stdin is not a terminal,
`pull` exits 2 with a message naming the bypass; it never hangs.

## Exit codes

Every command uses the same codes and fault domains; each section of
`cli.md` lists the causes for its command.

| Code | Domain | What the agent does |
| --- | --- | --- |
| 0 | success | Report. Also an idempotent re-run that changed nothing, and any `--plan` with nothing refused |
| 1 | archive/usage | Not an archive, or a marker or file newer than this tool ("upgrade llm-preserver"). Stop and report |
| 2 | user input | Fix the invocation: unknown id, no matching files, a bad flag, an unanswerable prompt, `remove` without `--yes`. A `remove` refusal that names pairings or recipes is for the human to decide, not a flag to add |
| 3 | local environment | Network down, disk full, `git` missing, another run holds the same repo, `pair test` off Linux or without `bwrap`. Report; do not clear claim markers by hand |
| 4 | hub-side | The hub or a git server failed (5xx, rate limit, a failed fetch). Retry later |
| 5 | integrity | A hash mismatch, drift found by `verify`, an altered source repo, or a `pair test` that ran and failed or timed out. Stop and report |
| 130 | interrupted | Ctrl-C. A `pull` prints a resume command as its last line; `remove` prints the re-run command |
| 129 / 143 | terminated | SIGHUP / SIGTERM; for `pull`, `sources`, `pair test`, and `admit`, the same unwind as 130 |

Two exit-0 cases need a look at the output: a `pull` with nothing left
to pull, and a `pull --max-rate` that deferred files over 50 GB (its
last lines name them and print the uncapped command to run later).

Per-command tables in `cli.md`:
[pull](cli.md#pull--download-files-from-a-hugging-face-repo) (the
table follows the gated-repo note),
[sources](cli.md#exit-codes-sources),
[pair](cli.md#--json-and-exit-codes-pair),
[admit](cli.md#--json-and-exit-codes-admit),
[verify](cli.md#verify--audit-the-archive-against-its-records),
and [remove](cli.md#remove--delete-a-model-or-some-of-its-files-from-the-archive).

## The `--json` envelope

`status`, `show`, `verify`, and the `sources`, `pair`, and `admit` commands
take `--json` and then write
exactly one JSON object to stdout, on one line. The full description is
[`cli.md` → `--json`, `--plan`, and agents](cli.md#--json---plan-and-agents).

| Field | Meaning |
| --- | --- |
| `schema` | `llm-preserver.sources.<add\|sync\|pin\|list>/1`, `llm-preserver.pair.<add\|list\|test>/1`, or `llm-preserver.<admit\|status\|show\|verify>/1` |
| `ok` | `true` exactly when `exit_code` is 0 |
| `exit_code` | The process exit code, the same with or without `--json` |
| `fault_domain` | `success`, `archive-usage`, `user-input`, `local-environment`, `hub-side`, `integrity`, `interrupted`, or `terminated` |
| `message` | The one-line summary a human would see |
| `data` | Per-command fields. On a `pair` or `admit` refusal: `{problems: [{code, input, detail}]}`, every problem at once, `code` 2 or 5 (5 wins the exit code); on a `sources` refusal: `{}`. For `status`, `show`, and `verify`: [`json-output.md`](json-output.md) |
| `next` | Follow-up or recovery commands, each `{argv, shell, why}`. Run `argv` as is; `shell` is the quoted, pasteable form for showing a human |

Progress events (git fetches, `admit`'s copy and hash steps, `verify`'s
models and files) go to
stderr as JSON lines, one object each. A usage
error the CLI framework itself catches (a missing argument, an unknown
flag) exits 2 with plain text and no envelope, so check the exit code
before parsing stdout.

The other commands have no `--json`. For those, the exit code is the
contract; the text is for reading, not a stable format. `pull
--progress` lines are documented for humans and agents to read, but
their wording may change between releases: match on meaning (a byte
count that moves, a nonzero rate), not exact text. See
[`cli.md` → Agent-driven pulls](cli.md#agent-driven-pulls---progress).

## Using an archive from the engine's side

The tool does not stage models for a runtime. When the agent builds
or starts an engine, it reads the pairing (`pair list --json`) for
the engine commit, the model files, and the launch line, clones the
archived source at that commit, and copies the model files to
fast local disk or links to them. Treat the archive as read-only
while doing so: copy out of it, never move.

## Sharing an archive between machines

If the archive is on a NAS path used by several hosts, upgrade every
host before the first use of a feature that changes the archive
format. The current cases are listed in
[`cli.md`](cli.md#upgrading-hosts-that-share-an-archive). An agent
that sees exit 1 with "upgrade llm-preserver" has hit one of them on
an older host.

## Not shipped yet

A packaged agent skill (a generated `SKILL.md` an agent can load, as
the `hf` CLI ships) is not part of the tool yet. Until it is, the
instruction block above and [`cli.md`](cli.md) are the agent's guide.
