# 0042 — Partly Paired Shard Sets

**Status:** shipped (PR #112)
**Last updated:** 2026-12-18
**Depends on:** 0033, 0037, 0041

Source: GitHub issue #111.

## Goal

A pairing records what a working setup needs. `pair add` takes one `--file`
per shard, so leaving a shard out is an easy mistake, and today nothing says
so: the pairing is recorded silently, `verify` calls it `intact`, and
`remove` deletes the shard it left out. Leaving a shard out can also be
right, when an engine reads that data from another repo.

This spec makes the tool state the fact: which shards of a set a pairing
does not name, and whether each is archived. It never says whether that was
deliberate; the pairing's `--note` can. It also makes `remove` stop before
deleting such a shard, because that loss may be permanent.

## Success criteria

### The fact

1. **One derivation, offline, no migration.** For each pairing and each
   model (or produced version) it names files of, take the shard sets spec
   0041 derives from that record. A set is **partly paired** when the pairing
   names at least one of its shards and not all of them. For each such set
   the result holds the model id, the set's name, how many shards it needs,
   how many the pairing names, and every shard not named, each marked
   archived or not. "Archived" means named by the record, as in spec 0041.
   `pairing.json` and `model-record.json` do not change. Counting is by shard
   number: a number is named when any of its files is, files past the total
   are ignored, and a named shard the record no longer holds still counts as
   named when its path is the one the set gives that shard (narrowed by Brian
   at review: the other cases need a record edited by hand).
2. **What is not reported.** A set the pairing names in full, and a set it
   names no shard of, produce nothing. Superseded copies are not shards of a
   set; only criterion 10 looks at them.
3. **Sets the tool cannot count** (`unrecognized`) are reported when an
   archived shard is not named, with no total claimed: `names 1 shard of
   <set>, a set the tool cannot count; not named: 2-3 (archived)`.
4. **A record that cannot be read** produces no statement about its sets and
   no new failure. What each command already says about that record stands.
   For a produced version this covers its recipe too (Brian, at review): the
   tool does not describe a version it cannot fully read.

### Showing it

5. **`pair add`** prints one `advisory:` line per partly paired set, with
   and without `--plan`, and on a re-run that finds the pairing already
   recorded. Shard numbers collapse into runs, as in spec 0041:

   ```text
   advisory: names 8 of 9 shards of acme/big-GGUF/gguf/Q8/big-Q8-*.gguf; not named: 8 (archived)
   advisory: names 2 of 5 shards of other/tables-GGUF/gguf/XS/tables-*.gguf; not named: 1-3 (not archived)
   ```

   A mixed list groups the archived shards first: `not named: 2 (archived), 3
   (not archived)`. The pairing is still recorded. The exit code does not
   change.
6. **`pair add` asks for the reason while it can still be given.** When a set
   is partly paired and the pairing has no note, one more `advisory:` line
   says that no note explains it and that a pairing cannot be changed later.
   Under `--plan` it names `--note`. After recording, it says that a re-run
   with `--note` records a second pairing beside this one; a `--plan` that
   finds the pairing already recorded says the same. An empty note counts as
   no note. With a note present the line is absent: the tool does not judge
   the text.
7. **`verify` and `verify --quick`** print the criterion 5 line under the
   pairing. The pairing still reads `intact`, and totals and exit codes are
   unchanged.
8. **`show`** prints the line under each listed pairing, for the shown model
   or version only, as it already does for that pairing's files.
9. **`--json`** carries the same facts as fields on existing schemas:
   - `pair add` data, each `verify` pairing, and each `show` pairing gain
     `partly_paired_sets`: a list of `{model_id, name, required, named,
     not_named: [{path, archived}]}`, empty when there are none. `required`
     is null for a set the tool cannot count. `model_id` is
     `@NAMESPACE/NAME/v<N>` for a produced version. `name` and `path` are
     relative to the model directory, as in `shard_sets`. In `show` the list
     covers the shown model or version only; `show` of a source URL does not
     gain the field.
   - It is null, not empty, when any of the pairing's records could not be
     read; the text output still prints the sets it knows. In `show` that is
     the shown model's or version's record only, since the list covers no
     other. A pairing that is itself unreadable has null. So has one using a
     produced version whose record or recipe cannot be read.
   - `pair add` data also gains `advisories`, the printed lines with their
     `advisory: ` prefix.

### Guarding `remove`

10. **`remove` refuses** (exit 2, before the preview and prompt, nothing
    deleted) when it would delete an archived shard of a partly paired set
    that the pairing does not name. The message names each pairing and the
    shards, says the tool cannot tell whether they are needed, and names the
    override. `--yes` does not override it. This check runs last: a paired file,
    an unreadable pairing or a recipe pin is reported first. A superseded
    copy of the left-out shard is guarded the same way while the pairing pins
    superseded copies of that set (added by Brian at review): after `pull
    --replace`, only that copy matches the files the pairing was made with.
    Replacing the left-out shard alone leaves no such pin, so its old copy is
    not guarded; that limit is documented, not closed (Brian, at review).
11. **`--allow-partly-paired`** lets that removal go ahead. The preview then
    still names the pairings, and the confirmation (or `--yes`) applies as
    usual. The re-run command printed on Ctrl-C carries the flag.
12. **The override covers only this check.** A file a pairing names, and a
    file a recipe pins, are refused as today, flag or not. Giving the flag
    when nothing needs it changes nothing. With `--version` it is refused as
    flag misuse (exit 2), because a paired version is never partly removed.
    When two files carry one unnamed shard number, deleting either needs the
    flag.

### Checks and docs

13. **The issue's reproduction** becomes a test: pair shard 1 of 3, see the
    advisory naming shards 2 and 3 as archived, have `remove` of shard 3
    refused, remove it with the flag, then see `verify` report shard 3 as not
    archived while the pairing stays `intact` with exit 0.
14. **Live check, read-only.** On the owner's archive, each of the four
    pairings from 2026-12-18 reports 8 of 9 (shard 8 archived) and 2 of 5
    (shards 1-3 not archived).
15. **Docs.** `docs/cli.md` (`pair add`, `show`, `verify`, `remove`, and that
    `pair test` does not catch an omission, because its sandbox mounts the
    whole archive) and `docs/json-output.md`. The `AGENTS.md` statement that
    an older tool cannot read a schema 8 record is corrected: it reads hub
    records as newer, and the real risks are in the 0.7.0 upgrade rule in
    `docs/cli.md`.
16. **Version 0.7.1.** No archive format change; hosts upgrade in any order.

## Non-goals

- Refusing a pairing, or changing an exit code, because a set is partly
  paired.
- Judging whether an omission is deliberate, or whether a note explains it.
- Explaining a partial set from the model's side (`2/5 shards; the 2 archived
  are used by pairing …`) and printing the pairing's note in `show`. That is
  the rest of issue #108, planned as spec 0043 on this derivation. The `gap
  add` command sketched in TODO.md is not planned (Brian, 2026-12-18).
- `status` and `pair list`. The issue names only `pair add`, `show` and
  `verify`, and `status` would pay a record read per companion model.
- Making `pair test` detect files a pairing does not name.
- A safetensors index, config or tokenizer the pairing does not name. Only
  shards are covered.
- Editing or retiring a pairing.

## Diagnosis

Reproduced on 2026-12-18 on `main` at `ac0f120` (0.7.0) with a temporary
archive holding three shards and a pairing naming only the first:

- `verify --repo` printed the pairing as `intact` and the model as `valid`.
- `remove --include '*00003-of*' --yes` deleted shard 3 and exited 0.
- `verify --repo` afterwards exited 0, printed `2/3 shards, missing 3` for the
  model, and still `intact` for the pairing, with nothing connecting them.

Cause, read from the code: `pairings/add.py` checks only the files named in
the request; `verify/pairings.py` checks only the files in `pairing.json`; and
`remove/pairing_guard.py` matches planned files against named paths and
SHA-256s. None of them asks which set a file belongs to.

## Notes

- **Decisions (Brian, 2026-12-18):** `remove` refuses unless a flag is given.
  Issue #108 is answered from the pairing, not by a `gap` command. One spec
  and one PR per issue. Confirmed at spec review: the flag's name, refusing
  it with `--version`, and leaving `status` and `pair list` alone.
- **Spec 0041's result must grow.** `ShardSet` lists the missing shards but
  not the archived ones, so membership cannot be read from it today. The
  published `shard_sets` JSON does not need the new field.
- **Cost.** `pair add` and `remove` read one small piece of metadata per shard
  set, as `status` already does. `verify` has derived most of these sets in
  the same run.
- **Version rule.** `AGENTS.md` bumps MINOR for a format or command-group
  change; one new flag on an existing command is taken as PATCH.

## Approved implementation plan

**Approved:** 2026-12-18, with its 11 read-back assumptions (folded into the
criteria above) and its size. Headings are demoted to nest here and the local
checkout path is removed; the text is otherwise verbatim.

### Plan: Partly paired shard sets (spec 0042)

All paths are relative to the repository root. I read the code but ran nothing.

#### Spec read-back

A pairing may name some shards of a split weight file and not others. The tool must state that: how many shards are named, which are not, and whether each of those is archived. `pair add`, `verify` and `show` print it and carry it in `--json`, with no change to verdicts, records or exit codes. `pair add` also asks for a `--note` when there is none. `remove` now refuses (exit 2) to delete an archived shard that such a pairing leaves out, unless `--allow-partly-paired` is given. This ships as 0.7.1.

**Gaps, and what this plan assumes**

1. Two files can claim one shard number, or a number can be past the total. Assumed: count by shard number, as spec 0041's tests already pin. A number is named if any of its files is. Files past the total are ignored, so `remove` does not guard them.
2. The pairing may name a shard the record no longer holds. Assumed: it still counts as named, because the set still needs it.
3. The wording for a mixed list is not given. Assumed: `not named: 2 (archived), 3 (not archived)`, archived group first.
4. The wording for a set that cannot be counted is not given. Assumed: `names 1 shard of <set>, a set the tool cannot count; not named: 2-3 (archived)`.
5. `model_id` for a produced version is not defined. Assumed: `@NAMESPACE/NAME/v<N>`, the form pairing targets use. `name` and `path` stay relative to the model directory, like `missing`. **This becomes a published field, so please check it.**
6. One of two records may be unreadable. Assumed: the JSON field is null for the whole pairing, while the text still prints the sets it knows.
7. The scope of `show --json` is not given. Assumed: the shown model or version only, as in the text. `show <source URL>` does not gain the field.
8. `--plan` may find the pairing already recorded with no note. Assumed: use the "after recording" wording. An empty note counts as no note.
9. `advisories` holds "the printed lines". Assumed: the exact text, `advisory: ` prefix included.
10. The order of refusals in `remove` is not given. Assumed: the new check runs last. A paired file, an unreadable pairing or a recipe pin is reported first, flag or not.
11. The Ctrl-C re-run command is not mentioned. Assumed: it carries `--allow-partly-paired` if that was given. `--yes` still never rides.

Nothing needs a `[DECISION NEEDED]`.

#### Files to touch

**Source, new**
- `src/llm_preserver/path_safety.py` — takes `escapes_model_dir` from `remove/models.py`, which re-exports it. **Required:** `coverage/derive.py` imports `remove.models`, which loads `remove/plan.py` and its guards. A guard that uses coverage would close an import cycle.
- `src/llm_preserver/pairings/partly_paired.py` — the one derivation, plus a per-run cache of each model's or version's shard sets.
- `src/llm_preserver/remove/partly_paired_guard.py` — `PartlyPairedError` (a `RemoveUserError`) and the check.
- `src/llm_preserver/cli/remove_hub.py` — split out of `cli/remove_cmd.py`.

**Source, changed**
- `coverage/models.py`, `coverage/derive.py` — `ShardSet` gains `held`: the archived file paths for each needed shard number. It stays out of the published `shard_sets` JSON.
- `pairings/request.py`, `pairings/add.py` — `PairResult` carries the sets. They are derived before any fetch.
- `cli/shard_text.py`, `cli/json_values.py` — the advisory wording and the JSON value, once each.
- `cli/pair_cmd/add.py` — prints the lines and adds both JSON fields.
- `verify/pairings.py`, `cli/verify_cmd/pairings.py`, `cli/verify_cmd/json_items.py`.
- `cli/show_cmd.py`, `show_pairings.py`, `show_produced.py`, `show_json.py`, `show_produced_json.py` — pass in the shard sets already derived, so no header is read twice. The shared `pairing_entry` stays as it is, because `pair list` must not gain the field.
- `remove/models.py`, `remove/plan.py`, `remove/pairing_guard.py` — `plan_removal(..., allow_partly_paired=False)`; `RemovePlan` carries the pairings for the preview. The paired-file guard returns its scan, so pairings are read once.
- `cli/remove_cmd.py`, `cli/remove_produced.py` — the flag, its refusal with `--version`, the preview and the re-run line.

**300-line limit**
- `cli/remove_cmd.py` is at 272 and would pass it. Move the hub previews, `_plan_hub` and `_refuse_paired` to `remove_hub.py`.
- `verify/pairings.py` is at 278 and should land near 290. If it passes 300, move `file_problem` and `not_on_disk` to their own module.
- Four test files are already at 276 to 283 lines, so new tests go in new files.

**Tests, new**
- `tests/partly_paired_shapes.py` — fixtures built on `pairing_shapes` and `coverage_shapes`.
- `tests/test_partly_paired.py` — each derivation rule once.
- `tests/test_cli_partly_paired.py` — one wiring test per command and output form, plus the issue's reproduction (criterion 13).
- `tests/test_remove_partly_paired.py` — the guard.

**Tests, retargeted (none deleted)**
- `tests/test_coverage_gguf.py:95`, `tests/test_coverage_index.py:65` — exact `ShardSet` equality; add `held`.
- `tests/test_coverage_names.py` — extend the duplicate-number and past-the-total tests to check `held`.
- `tests/test_cli_verify_json_sections.py` — the pairing key set and one exact dict.
- `tests/test_cli_show_json.py:150-151`, `tests/test_cli_show_json_produced.py:251-257` — these pin `show` pairings as equal to `pair list` entries. Compare them without the new field.
- `tests/test_cli_remove_produced.py` — add the new flag to the flag-misuse cases.
- `tests/test_cli_reads_golden.py` — must pass unedited.

**Docs and version**
- `docs/cli.md` — `pair add`, `pair test`, the pair JSON table, `show`, `verify`, `remove` with its exit-2 row, and the upgrade section.
- `docs/json-output.md` — the new fields, and the sentence saying a pairing entry is what `pair list` gives.
- `AGENTS.md` — the wrong schema 8 sentence, and the state block.
- `pyproject.toml` and `uv.lock` to 0.7.1. Run `uv lock`; do not search and replace, because `annotated-types` is also at 0.7.0.
- Close-out: spec status, `docs/specs/README.md`, the `TODO.md` `## Shipped` entry, `docs/session-notes.md`.

There is no migration and no schema change.

#### Order of operations

Each numbered step starts with failing tests (test-first subagent) and ends with something you can run.

1. **`pair add`, end to end.**
   - Move `escapes_model_dir`. Then import `llm_preserver.coverage` and `llm_preserver.remove` first, each in a fresh interpreter, to prove there is no cycle.
   - Add `held`, the derivation, the wording and the JSON value.
   - Wire `pair add`: plan, record, re-run, note line, `--json`.
2. **`verify` and `verify --quick`**, text and JSON. The pairing stays `intact`; totals and exit codes do not change.
3. **`show`** for a hub model, a companion and a produced version, text and JSON.
4. **`remove`.** Split `remove_cmd.py` first with no behavior change and the existing tests green. Then add the guard, flag, preview and re-run line, and finish the criterion 13 test.
5. **Docs, version and lockfile.** Include the docs sweep.
6. **Verify.**
   - Run the full gate in the background with the tree untouched.
   - Run every new guard test against the code without the guard, to prove it can fail.
   - Run `/review` and `/review-adversarial`.
7. **Live check, after asking the owner.** Use `show` and `verify --quick --repo` only. A full `verify` can rewrite manifest files, so it is not read-only.
8. **Close-out** as the branch's last commit, once the PR number exists.

#### Risks / open questions

- **`remove` changes for scripts.** Some `remove --include ... --yes` runs that exit 0 today will exit 2. Say so in the release notes.
- **Older hosts stay unguarded.** Hosts can upgrade in any order, but a 0.7.0 host's `remove` still deletes an unnamed shard silently. Put that in the upgrade section.
- **Whole-model `remove` rarely reaches the new check.** The pairing names a file of that model, so the existing paired-file refusal fires first. The flag matters for `--include`.
- **Unrecorded shards are not protected.** "Archived" means named by the record, so a shard that is only on disk can be removed without a refusal.
- **`verify` cost.** The pairings step reads one small header or index per shard set again, once per run. Reusing the model audit's results would save that but needs more wiring. I recommend not doing it unless the live run is slow.
- **Size.** This touches far more than five files, so plan approval must cover that.

#### Out of scope (won't touch)

- `status` and `pair list`, in text or JSON.
- Issue #108's remaining half (spec 0043) and any `gap` command.
- Refusing a pairing, judging a note, or editing or retiring pairings.
- Making `pair test` detect an omission. It gets a docs note only.
- Files other than shards that a pairing leaves out (index, config, tokenizer).
- `pairing.json`, `model-record.json` and the published `shard_sets` fields.
