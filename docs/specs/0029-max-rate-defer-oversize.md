# 0029 — Capped pulls defer over-limit files

**Status:** shipping (PR pending; live `--plan` on the Hy4 repo owed)
**Last updated:** 2026-11-30

## Goal

Spec 0028 made a capped pull (`--max-rate` or `LLM_PRESERVER_MAX_RATE`)
refuse before any transfer when its selection holds a file over the
client's plain-HTTP limit (50 GB). That protects staged bytes, but it
leaves the human with nothing to run while the link is busy. Live
trigger (2026-11-30): a capped pull of
`alesha-pro/Hy4-flash-Uncensored-GGUF` holds 4 shards over the limit
(245.9 GiB: both shards of `IQ2_XXS` and `Q3_K`, including a
47.6 GiB shard that is 51.1 GB) and 31 files under it (1.0 GiB). What
the human wants is to archive every file the cap can fetch now, and
pull the large ones uncapped later, when the link is free.

A capped pull now **defers** over-limit files instead of refusing.
It warns in plain sight which files it is leaving out and why. It
archives the rest at the cap. Then it prints two commands: one to
re-run the same capped pull, and one to pull the deferred files
without the cap. The second command clears the environment variable
for that one command, so it runs uncapped even in a shell that
exports `LLM_PRESERVER_MAX_RATE`.

This is safe where 0028's per-file recovery was not (the queued
staging bug that forced its refuse-before-transfer): the follow-up is
the same pull without the cap, so its selection contains the capped
pull's and any staged capped bytes are reused, and a capped pull that
deferred files keeps its staging leaf (criterion 5).
Product context: `docs/specs/0000-product.md`.

## Success criteria

1. **Defer, don't refuse.** A capped pull whose to-download set holds
   files with a declared size over the limit plans without them and
   proceeds. Already-archived files are not part of the check (as in
   0028). Uncapped pulls are unchanged.
2. **A warning that is easy to see.** At planning, before the size
   confirmation and any transfer, the pull prints a `WARNING` block on
   stderr. It names each deferred file with its size and says why
   (over the 50 GB limit of the plain HTTP path that `--max-rate`
   needs) and that the file will not be downloaded by this pull. The
   block is not a single long line. Each file goes on its own line.
   <!-- assumption: the block format mirrors the tool's existing
   WARNING lines (log level prefix), one header line then one indented
   line per file. -->
3. **Totals reflect what is fetched.** The download total, the
   `(N of M files)` count, the disk preflight, and the size
   confirmation cover only the files this pull will fetch. The
   deferred files are named, not counted toward the total.
4. **Commands at the end.** After a successful capped pull that
   deferred files, the final lines are:
   - the WARNING repeated in short form (how many files were deferred
     and their total size), because a multi-hour pull scrolls the
     planning warning off screen;
   - a re-run command: the same pull, capped (the 0007/0024
     resume-hint shape, `--max-rate` written as a flag even when the
     cap came from the environment);
   - **one** uncapped command: the capped pull's own shape (its
     `--include` patterns or `--whole-repo`, `--replace`, `--role`,
     `--base-model` and the other replayed flags), without
     `--max-rate`, prefixed `env -u LLM_PRESERVER_MAX_RATE`. The line
     says it runs uncapped and that the prefix clears the variable for
     that one command. Everything else the selection holds is archived
     by then, so only the deferred files transfer, and they land in the
     same artifact, with the same doc layout, as the capped pull's
     files (review round, Brian 2026-11-30: a follow-up naming only the
     deferred files could land in another artifact, e.g. a safetensors
     shard in `hf-snapshot/` beside a `gguf/` capped pull, and archive a
     second README; the capped re-run then kept calling the file "not
     archived yet"). It carries `--revision <commit>`, the commit the
     archived files are recorded at: the hub commit this run planned
     against when it writes the record, otherwise the artifact's
     recorded commit (review round 2, Brian 2026-11-30: unpinned, an
     upstream re-upload of any weight the capped run archived stops the
     follow-up at the immutability check, exit 5, and nothing printed
     could then fetch the deferred files). Pinning to the *recorded*
     commit, not the hub's current one, is what keeps the plan
     checkpoint's concern away: the `--revision` guard compares against
     exactly that commit.
5. **Ordering is stated, and staging is kept.** The uncapped
   command's lead-in says to run it after this pull has finished, and
   it is not printed on an interrupted or failed capped pull, only the
   capped resume (exit 130 and the existing error paths). Because the
   follow-up's selection contains the capped pull's, a capped file
   still sitting in staging is part of the follow-up's own download and
   is reused, never cleared. **A capped pull keeps its staging leaf
   while it holds a complete staged deferred file** (exact hub size at
   its staging path, the rule `already_staged_bytes` already applies;
   review rounds 1 and 2, Brian 2026-11-30): a deferred shard staged by
   an earlier, interrupted uncapped pull would otherwise be deleted by
   the capped pull's success cleanup, a regression from 0028, which
   refused that pull. Otherwise the leaf is cleared as usual: kept
   bookkeeping alone made `verify` report a healthy pull as an
   abandoned download, and its docs point at `remove`. The follow-up
   reuses the staged file and clears the leaf when it succeeds.
6. **`--plan` shows the same thing.** A capped `--plan` lists the
   deferred files in the same WARNING block, excludes them from the
   totals, and prints both commands. Exit 0.
7. **A no-op still defers.** A capped re-pull where everything under
   the limit is already archived and only deferred files remain prints
   the WARNING and the uncapped command, downloads nothing, and exits
   with the same code as criterion 8. The no-op lines ("every selected
   file is already archived", "nothing new to pull") name the deferred
   count instead, since they are false when files were deferred.
8. **Exit code.** A capped pull that deferred files and archived the
   rest exits 0 (Brian, 2026-11-30: the human asked for the cap and the
   pull did what it said; the WARNING carries the news).
9. **Nothing left but docs: refuse, as 0028 does.** When files were
   deferred and the set left to fetch holds no weight file (the
   tool's existing weight classification), the capped pull refuses
   before any transfer at exit 2 with 0028's message and the uncapped
   command of criterion 4, which finishes the whole pull in one run
   (Brian, 2026-11-30: a docs-only "success" is noise). A weight this pull adopts or recovers counts as a weight
   left. An empty set
   left to fetch is criterion 7's no-op, not this refusal. On
   `alesha-pro/Hy4-flash-Uncensored-GGUF`, `--include '*Q3_K*'`
   refuses, while the whole repo defers 4 shards and archives
   `mmproj-Hy4-flash-bf16.gguf` plus the configs and tokenizer.
   `mmproj-*.gguf` counts as a weight: the only classifier is
   `selection.is_weight_file`, and it matches on the `.gguf` suffix.

10. **Undeclared sizes are unchanged.** A file the hub lists with no
    size can only be caught when the client refuses it mid-transfer.
    That stop keeps its 0028 behavior and wording.
11. **Interactive and discover paths match.** The pick-files flow
    (`discover` hand-off and interactive `pull`) shows the same WARNING
    before its size confirmation, and the interactive resume hint
    (spec 0007) stays capped.
12. **Docs.** `docs/cli.md` "Capping download speed" replaces the
    "Files over 50 GB need an uncapped pull" bullet with the defer
    behavior and the two commands; the exit-code table drops "a capped
    pull reaching a file over the plain-HTTP limit" from exit 2 for
    declared sizes (it stays for the undeclared-size stop).

## Non-goals

- Fixing the queued `--include` staging bug. This spec avoids it
  (criterion 5) rather than fixing it: bytes staged by an earlier pull
  of a *different* selection can still be cleared by any successful
  pull, capped or not, as on `main`.
- Changing the every-weight question. It counts the human's whole
  selection, deferred files included, and is asked before the deferral
  WARNING, because the follow-up completes that selection (review
  round, Brian 2026-11-30). As before, it is asked only when the run has
  something to fetch, adopt or recover (spec 0014), so a deferred-only
  re-pull asks nothing.
- An `--exclude` flag, or a flag to opt back into 0028's refusal.
- Capping Xet. The client has no bandwidth setting (0028 Notes).
- Deciding whether a partly archived split quant is usable. The
  WARNING says what was left out; the record already shows what is in.

## Output contract

Fixed before test-first so tests and code share one source. `<limit>`
is `50,000,000,000` (from `http_download_limit()`), sizes use
`human_size`, paths are `clean_text`-scrubbed, `N file(s)` agrees in
number ("1 file is" / "4 files are").

**Planning WARNING block** (pull, stderr, `logger.warning` on the
`llm_preserver.cli.pull_exec.http_limit` logger, one record per line,
emitted from the `on_planned` seam, so before the size confirmation):

```text
WARNING ...: 4 files are over the <limit>-byte limit of the plain HTTP path --max-rate needs, so this pull will not download them (245.9 GiB deferred):
WARNING ...:   Hy4-flash-IQ2_XXS-00001-of-00002.gguf (47.6 GiB, <bytes:,> bytes)
WARNING ...:   ... one line per deferred file, plan order
```

**End lines** (stdout, after the pull's final line, success path only):

```text
pulled <repo> into <model_dir>
WARNING: deferred 4 files (245.9 GiB) over the plain-HTTP limit; they are not archived yet
to re-run this pull capped: llm-preserver pull <repo> <archive> --include <patterns> --max-rate 20M
after this pull has finished, pull the deferred files without the cap (env -u clears LLM_PRESERVER_MAX_RATE for this one command): env -u LLM_PRESERVER_MAX_RATE llm-preserver pull <repo> <archive> --include <patterns>
```

- The `WARNING:` line uses `typer.secho` (yellow, bold).
- The re-run line is `compose_resume_hint` with a `lead_in` of
  `RERUN_CAPPED_LEAD_IN = "to re-run this pull capped"`.
- The last line is `compose_uncapped_rerun(...)`: the same shape
  arguments as `compose_resume_hint` minus `max_rate`, lead-in
  `DEFERRED_LEAD_IN`, prefixed `env -u LLM_PRESERVER_MAX_RATE`, with
  `revision=follow_up_commit(prep, moved=...)` (criterion 4's pin).
- **No-op** (criterion 7): the final line is
  `<repo> has nothing to pull under the cap; 4 deferred files are not archived yet in <model_dir>`,
  then the `WARNING:` line and the uncapped command; no re-run line.
  The core INFO line becomes `nothing to pull under the cap: every
  other selected file is already archived in <model_dir>; 4 deferred`.
  A metadata-only run (`--role` / `--base-model`) with deferred files
  ends `<repo>: recorded the metadata you passed, no files pulled; 4
  deferred files are not archived yet`, then the same two lines.

**Docs-only refusal** (criterion 9): `PullHttpLimitError` (exit 2,
`rerun_uncapped=True`) with 0028's message naming the files, ending
`...refused before downloading anything: run it without the cap with
the command below`. Then on stderr one line,
`to run this pull without the cap: env -u LLM_PRESERVER_MAX_RATE
llm-preserver pull ...` (the capped pull's shape, as criterion 4), and
nothing after it. The undeclared-size transfer-time stop keeps 0028's
per-file command and capped resume, byte-identical (criterion 10).

**`--plan`** (stdout): deferred rows end in
`  — deferred: over the plain-HTTP limit`; `total to download` and
`(N of M files)` exclude them (M = selected minus deferred). After the
report, the same header and per-file lines as `typer.secho` lines
prefixed `warning: `, then the capped command (`to continue this pull
later: ...`, existing lead-in) and the uncapped command as the last
line, with the lead-in `after the capped pull above has finished, pull
the deferred files without the cap (...)` (a plan has no "this pull"
that finished). A docs-only remainder prints `warning: ...so the capped
pull would be refused before downloading anything...` (0028's wording)
and the one `to run this pull without the cap` command, exit 0.

**API:** `prepare_pull(..., defer_over_http_limit: bool = False)` and
`pull_model(..., defer_over_http_limit: bool = False)`;
`PullPreparation.deferred: tuple[PlannedDownload, ...] = ()`;
`on_planned: Callable[[PullPreparation], None] | None`;
`compose_uncapped_rerun(repo_id, archive_path, *, <compose_resume_hint's
shape kwargs minus max_rate>, lead_in=DEFERRED_LEAD_IN) -> str | None`;
`compose_resume_hint(..., lead_in=RESUME_HINT_LEAD_IN)`;
`PullHttpLimitError(message, paths, *, rerun_uncapped=False)`.
All exported from `llm_preserver.cli.resume_hint`.

## Implementation plan

Approved at the plan checkpoint (Brian, 2026-11-30), scope over the
5-file threshold included.

- **Where deferral happens:** inside `prepare_pull`, right after
  `plan_downloads`, so already-archived and adoptable files are never
  deferred. Every total but the every-weight gate is computed after
  it, so `needed_bytes`, the disk preflight, the size confirmation, progress
  and the record all see only the fetched set. New
  `PullPreparation.deferred: tuple[PlannedDownload, ...]`;
  `prep.selected` stays the human's selection. The `on_planned` seam
  takes the `PullPreparation`.
- **CLI:** `http_limit.py` owns the WARNING block, the criterion 9
  refusal and the end lines; `resume_hint/recovery.py` gains
  `compose_uncapped_rerun`; the end lines print from
  `echo_pull_outcome`, which only the success path reaches, so Ctrl-C,
  declines and errors print only what they print today. `--plan` reads
  `prep.deferred`. `pull_report.py` marks deferred rows instead of
  calling them already archived.
- **Passes:** (0) neutral refactor, gate green: `_size_confirmation`
  moves from `pull.py` (297 lines) to `pull_preflight.py`, and the
  `run_pull` closures move from `flow.py` (292) to a new
  `pull_exec/callbacks.py`; (1) failing tests, including flipping the
  0028 refusal tests that select SMALL + BIG to a docs-only selection,
  which still refuses; (2) core; (3) CLI; (4) mutation-prove the
  guards, docs, gate, reviews; (5) live `--plan` on the Hy4 repo in a
  scratch archive.
- **Review round (2026-11-30):** both reviewers reproduced the staged
  deferred shard deleted by the capped pull's cleanup, and the
  adversarial reviewer reproduced a follow-up landing in another
  artifact, a pasted `--plan` command clearing staged capped bytes, and
  a duplicate README after a `--whole-repo` refusal. Brian's calls
  (same-shape follow-up, keep staging, keep the every-weight question)
  are recorded in criteria 4, 5 and the non-goals. Round 2 (both
  reviewers, after the redesign) confirmed every round-1 defect fixed
  and found two more, both Brian's calls: pin the follow-up to the
  archived commit, and keep staging only for a complete staged deferred
  file. Also fixed: an interactive `--plan` that would be refused
  printed the capped command before the one uncapped command.

## External references

- `huggingface_hub` `constants.MAX_HTTP_DOWNLOAD_SIZE` (50 GB at the
  lock), read only through `hub/http_path.py`, as in spec 0028.
