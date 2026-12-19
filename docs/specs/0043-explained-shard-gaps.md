# 0043 — Explained Shard Gaps

**Status:** shipped (PR #113)
**Last updated:** 2026-12-18
**Depends on:** 0033, 0037, 0041, 0042

Source: the rest of GitHub issue #108 (acknowledging a deliberate gap).

## Goal

A record can hold part of a shard set on purpose: an engine reads two shards
of one repo and the rest from another. Spec 0041 reports such a set as
partial on every audit, with nothing to say that it is meant. The pairing that
uses those shards is already in the archive, and its note can say why, but
the two facts are printed apart. This spec joins them: where a partial set is
reported, the tool names the pairing that uses the archived shards, and
`show` prints that pairing's note. A partial set no pairing names gets a
pointer to `pair add --note`. No command, record field, or archive format is
added.

## Success criteria

### The fact

1. **Which pairings name a set.** A pairing **names** a shard set when it
   names, by path, at least one of the set's archived shards and none of its
   missing ones. It is derived on each run from `pairings/` and the record,
   offline, for hub models and produced versions, companions included
   (wherever the pairing is filed). Model ids compare ignoring case, as
   elsewhere. When two files carry one shard number, naming either counts.
2. **A pairing that names a missing shard does not count.** It needs a file
   the archive lacks, so it shows the gap to be a fault, not a choice;
   `verify` already reports that file under the pairing.
3. **Which pairing is printed** when several name the set: the newest one
   that has a note, else the newest one. Newest is by `created_at` in UTC,
   then id. The others are counted (`and 3
   more`). A note of only whitespace is no note. The tool prints the note and
   never judges whether it explains the gap.

### Showing it

4. **`verify` and `verify --quick`**: the advisory of a partial set ends with
   the pairing:

   ```text
     advisory: gguf/XS/tables-*.gguf: 2/5 shards (split.count), missing 1-3; named by pairing acme/big-GGUF/2026-12-18-engine-4 and 3 more
   ```

   The id is always written in full, `<filed-under>/<id>`, as `pair test`
   takes it. Where the line already carries a note of its own about the
   count, the ending comes after it.
5. **`show`** ends the set's line the same way and prints the note on the
   next line, two spaces deeper than the set's line, whole, its line breaks
   made spaces: `  note: <text>`. A login in front of a URL's host is
   hidden (ADR 0005 rule 9). With no note
   there is no second line.
6. **A partial set that no pairing names** gets this ending in `verify` and
   `show` instead:

   ```text
   ; no pairing names it (if the gap is meant, 'pair add --note' can record why)
   ```

   It is left out when it might be false: when any pairing in the archive
   could not be read (invalid, a newer schema, or `pairings/` itself), or
   when a pairing names one of the missing shards, or the safetensors index
   the set is called by. Naming the index does not count as naming the set
   (criterion 1): an index asks for every shard, so it explains no gap.
7. **`status`** adds ` (paired)` after the count of a model's one partial
   set when a pairing names it: `ok · 2/5 (paired)`. With several incomplete
   sets it adds how many of the partial ones are: `ok · 2 partial shard sets
   (1 paired)`. The mark comes last in the cell, and is absent when no
   pairing names the set. It prints no pointer.
8. **Other sets read as before.** A complete set and an unrecognized one get
   no ending in any text output.
9. **`--json`**: every entry of `shard_sets` in `status`, `show` and `verify`
   gains `named_by`, a list of `{model_id, id, note}` for the pairings of
   criterion 1, in the order of criterion 3 (the printed one first, then the
   rest newest first). It is given for a set in any state. `note` is null when
   the pairing has none, and otherwise the note as stored, with a URL login hidden. `model_id` is the id
   the pairing is filed under. The list is null, not empty, when no readable pairing
   names the set and some pairing could not be read. Schema names stay as they
   are: adding a field does not change them (ADR 0005).
10. **Nothing else changes**: integrity words, totals, exit codes, and what
    any command writes. Pairings that cannot be read at all never stop a
    model from being checked; what each command says about them stands.

### Checks and docs

11. **Issue #108's remaining case** becomes a test: a 2/5 set whose two shards
    a pairing filed under another model names, with a note. `verify`, `show`
    and `status` each connect the two, in text and in `--json`; removing the
    pairing's directory from the test archive brings the pointer back.
12. **Live check, read-only**, on the owner's archive: the one partial set
    of the 2026-12-18 pairings reads as named, with its note in `show`.
13. **Docs**: `docs/cli.md` (`status`, `show`, `verify`, and `pair add`'s
    section on naming only some shards), `docs/json-output.md`,
    `docs/agents.md` if a rule there covers partial sets.
14. **Version 0.7.2.** No archive format change; hosts upgrade in any order.

## Non-goals

- `gap add`, or any other place to store a reason (Brian, 2026-12-18).
- Judging whether a gap is deliberate or a note explains it.
- Hiding the advisory of a set a pairing names. It stays visible.
- Suggesting a download of the missing shards.
- Comparing the pairing's SHA-256 with the current file. After `pull
  --replace` the pairing still names the path; which bytes it pins is what
  `verify` says in the pairing's own block.
- Printing every pairing's note in `show`; only the one printed for a partial
  set. `pair list` prints them all.
- Editing or retiring a pairing.

## Notes

- **Approval.** Brian asked on 2026-12-18 for this issue to be worked to
  completion unattended, taking the recommended choices. The design (derive
  from the pairing, show its note, no `gap` command, a pointer when there is
  none) was approved before spec 0042. The choices below were made under that
  instruction and are listed for review on the PR.
- **D1. `named by`, not `explained by`.** The tool checked that the pairing
  names the shards. Whether that explains the gap is the reader's call.
- **D2. A known pairing is printed even when another could not be read.** It
  is a positive fact. Only the claim "no pairing" needs every pairing read.
- **D3. The pointer is in `verify` and `show`, not `status`.** A table cell
  has no room for it, and its own pairing column already says when a
  model has no pairing at all.
- **D4. The newest pairing with a note wins.** A correction is a new pairing
  beside the old one, so the newest is the best guess; one without a note
  would hide the reason an older one gives.
- **D5. `verify` reads the pairings once, before the models.** One recorded
  during a long run is not seen until the next.
- **D6. A pairing of the index alone drops the pointer, no more** (found by
  both reviewers). Counting it as naming the set would overstate, and leaving
  the pointer said something false about a file the pairing names.
- **Cost.** `verify` reads every `pairing.json` once more, before the models.
  `status` and `show` already read them.
- **Version rule.** One added JSON field and changed advisory text, no
  command, no format: PATCH, as 0.7.1 was.

## Approved implementation plan

**Approved:** 2026-12-18, under Brian's instruction to run unattended and take the
recommended choices. Its assumptions are folded into the criteria above, and D3
is reworded as it suggests. Headings are demoted and local paths removed; the
text is otherwise verbatim.

### Plan: Explained shard gaps (spec 0043)

All paths are relative to the repository root. I read the code and tests but ran nothing.

#### Spec read-back

Where the tool reports a partial shard set, it should also name the pairing that uses the archived shards. `show` adds that pairing's note. If no pairing names the set, `verify` and `show` point to `pair add --note`, but only when "no pairing" is certain. `status` gets a short `(paired)` mark, and each `shard_sets` entry in `--json` gains `named_by`. Nothing is stored, no verdict or exit code changes, and it ships as 0.7.2.

- Gap: "newest" is not defined — assumed: `created_at` in UTC, then id, as the existing `newest()` does.
- Gap: where `(paired)` goes in longer `status` cells — assumed: always at the end, as in `ok · 1/2 filename-derived (paired)` and `ok · 1 partial, 1 unrecognized shard sets (1 paired)`. Nothing is added when the count is zero.
- Gap: the scope of "could not be read" — assumed: anywhere in the archive. It covers invalid files, newer-schema files, and a `pairings/` that cannot be walked.
- Gap: JSON when the only pairing names a missing shard — assumed: `named_by` is `[]` if every pairing was read, and the text has no ending. If another pairing qualifies, that one is printed as usual.
- Gap: two files can carry one shard number — assumed: naming either file names the shard (spec 0042's rule).
- Gap: a set's line may already end with its own note — assumed: the new ending comes after it.
- Gap: how far `show` indents the note — assumed: two spaces deeper than the set's line, for hub models and produced versions.
- Gap: form of the note — assumed: text collapses line breaks to spaces. JSON keeps the note as stored, with a whitespace-only note as null. The usual removal of logins from URLs applies to JSON.
- Gap: `model_id` in `named_by` — assumed: the id the pairing is filed under, without a version.
- Gap: a pairing recorded during a long `verify` — assumed: not seen, because pairings are read once, before the models.

Nothing is marked `[DECISION NEEDED]`.

#### Files to touch

**Source, new**
- `src/llm_preserver/pairings/naming.py` — the one derivation. Input: the pairing index (or None), a home id, and its shard sets. Output per set: the naming pairings in criterion 3 order, whether any pairing names a missing shard, and whether every pairing was read. It compares each pairing's `paths_in(home)` with `ShardSet.held` and `ShardSet.missing`.

**Source, changed**
- `src/llm_preserver/pairings/index.py` (272 lines) — a public newest-first sort beside `newest()`, using the same key.
- `src/llm_preserver/cli/shard_text.py` — the endings, the note line, and the `status` mark. Only partial sets get them.
- `src/llm_preserver/cli/json_values.py` — `record_facts` takes the index and the home id, and `shard_sets_json` adds `named_by`. Make both parameters required, so a forgotten caller fails mypy instead of publishing null.
- `src/llm_preserver/cli/show_cmd.py`, `show_pairings.py`, `show_produced.py` (all in `cli/`) — text. Read the index before the shard-set block and pass it to `echo_pairings`, so pairings are still scanned once.
- `src/llm_preserver/cli/show_json.py`, `show_produced_json.py`, `status_json.py` — pass the index and home id they already have.
- `src/llm_preserver/cli/archive_cmds.py` — pass the index and home id to `coverage_suffix`.
- `src/llm_preserver/cli/verify_cmd/command.py` (254 lines) and `pairings.py` — one early scan after `out.begin()`, without closure or test results. It turns `SourceError` and `OSError` into None. The later pairings section still reports the fault as today.
- `src/llm_preserver/cli/verify_cmd/text_output.py`, `json_output.py`, `render.py`, `produced.py`, `json_items.py` — carry the index to the model and version output.

**Tests, new**
- `tests/test_shard_naming.py` — each derivation rule once:
  - a companion pairing, a produced version, and ids that differ in case
  - a named missing shard, and a set in any state
  - ordering, including a whitespace-only note
  - the "not every pairing was read" flag
- `tests/test_cli_shard_naming.py` — wiring:
  - `verify` full, `--quick` and `--repo`; `show` for a hub model and a produced version; the `status` cells
  - `named_by` in all three commands, including null
  - the pointer, and both cases that suppress it
  - a symlinked `pairings/` does not stop the model checks
  - criterion 11 end to end

  Reuse `tests/partly_paired_shapes.py`: its `pair_most` already builds the 2/5 set named from another model, with a note. Split this file if it nears 300 lines.

**Tests, retargeted (none deleted)**
- `tests/json_read_shapes.py` — add `named_by` to `SHARD_SET_KEYS`.
- `tests/test_cli_status_json.py:85` (294 lines, one line to add) and `tests/test_cli_verify_json.py:225` — exact dicts gain `"named_by": []`.
- `tests/test_cli_reads_golden.py`, `test_cli_coverage.py`, `test_cli_partly_paired.py` — should pass unedited. If one fails, find out why before changing it.
- `tests/test_pairings_index.py` is at 300 lines, so add nothing there. The ordering tests go in `test_shard_naming.py`.

**Docs and version**
- `docs/cli.md` — "Naming only some shards of a set", "Incomplete shard sets", the `Shard sets:` block in `show`, the `advisory` bullet in `verify`, and a 0.7.2 entry in the upgrade section.
- `docs/json-output.md` — the `named_by` row, when it is null, and that a pairing naming a missing shard is left out although it may appear in `partly_paired_sets`.
- `docs/agents.md` — rule 5 covers incomplete sets, so have it report `named_by` too.
- `pyproject.toml` to 0.7.2, then `uv lock`. Do not search and replace in the lockfile.
- Close-out: spec status, `docs/specs/README.md`, `docs/session-notes.md`, `AGENTS.md` (state block, next number 0044), and `TODO.md` (tick the item at line 831, the "Next spec" header, a `## Shipped` entry).

No migration, schema change or new dependency.

#### Order of operations

Steps 1-4 start with failing tests (test-first subagent) and end with something runnable.

1. **`show` text**, hub model and produced version: derivation, wording, wiring. It already reads pairings, so it is the shortest path to visible output.
2. **`verify` and `--quick` text**: the early scan, then the endings. Check that totals and exit codes do not move.
3. **`status` text.**
4. **`--json` for all three commands**, then finish the criterion 11 test.
5. **Docs, version, lockfile**, with the docs sweep.
6. **Verify**: full gate, `/review` and `/review-adversarial`. Break each suppression rule once to prove its test fails, restoring from file copies, not `git checkout`.
7. **Live check** (criterion 12) with `show`, `status` and `verify --quick --repo` only. A full `verify` can rewrite manifest files, so it is not read-only.
8. **Close-out** as the branch's last commit, once the PR number exists.

#### Risks / open questions

- **Two spellings of a produced version.** Summaries use `@NS/NAME v1`; pairing targets use `@NS/NAME/v1`. Passing `summary.model_id` as the home id would silently match nothing and print a false pointer. Pass the home id explicitly and test a produced version in every command.
- **A false "no pairing names it"** is the worst error here. Both suppression rules need tests in `verify` and `show`.
- **`verify` output is built in two places.** `JsonOutput.version` and `produced_section` both build version items, so both need the index.
- **Text consumers.** A script matching a whole advisory line will see a longer one. Mention it in the release notes.
- **D3 is slightly off.** It says `status` already marks such a model `unpaired`. That is false when a pairing uses another file of the model. Behavior is unaffected; I suggest rewording it.
- **Size.** About 17 source files, most with small edits. That is past the repo's five-file "ask first" rule, so list it on the PR with the assumptions above.

#### Out of scope (won't touch)

- A `gap` command or any stored reason, and judging a note or a gap.
- `pair add`, `pair list`, `pair test` and `remove`.
- The existing `advisory: names ...` lines and `partly_paired_sets`, even where `show` now says something similar twice.
- Comparing SHA-256s, suggesting downloads, and editing or retiring pairings.
- Reusing the early scan for `verify`'s pairings section. The spec accepts the second read.
