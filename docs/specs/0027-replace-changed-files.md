# 0027 — Replace Changed Files

**Status:** shipping (PR pending; live check owed)
**Last updated:** 2026-11-20

## Goal

When a file that is not a weight changes upstream, the pull stops and
leaves no way out except deleting the file by hand. The live trigger
(2026-11-20) was a re-pull of `tencent/Hy4-flash`:

```text
error [integrity]: hf-snapshot/chat_template.jinja (in
/archive/models/tencent/Hy4-flash) is recorded with size 17250 but the hub
reports size 17235 and publishes no hash to compare; the archive is
payload-immutable — replacing or adding the new content requires an
explicit choice
```

The stop is correct: the archive never overwrites in silence. The
error, though, names no choice. `--refresh-docs` does not apply here,
because `is_doc_file` covers only README, LICENSE, LICENCE, NOTICE,
COPYING and USE_POLICY. The only recovery today is two commands, and the
first one permanently deletes the archived file: `remove --include
'hf-snapshot/chat_template.jinja'`, then the original pull again. That
delete throws away the template that shipped with the weights the
archive holds. For a preservation tool, that file is the more valuable
of the two copies. Chat templates, `generation_config.json`, and
tokenizer configs are the files upstream most often fixes after release,
so this stop will recur.

This spec adds `pull --replace PATTERN`. It is an explicit flag that
names the files to replace and applies to any changed file that is not a
weight. The superseded copy is **kept**, not discarded (Brian's call,
2026-11-20). It moves aside under a dated name, stays locked, and is
listed in the record, so the archive keeps both what shipped and what
upstream fixed. `--refresh-docs` adopts the same keep-the-old-copy
behavior, which closes the TODO item about `--refresh-docs` discarding
the archived model card.

`is_doc_file` is deliberately **not** widened. It also decides which
files ride along on every pull, where docs are moved on GGUF pulls
(`selection.py:81`), and the labels in `archive_status.py` and
`pull_report.py`. Adding `chat_template` to it would change where
templates land and when they are fetched, and would fix one filename
out of a class.

## Success criteria

1. `pull <repo> <archive> --replace PATTERN` is repeatable and uses the
   `--include` fnmatch language, matched against **hub** paths (the
   same paths `--include` matches). A changed, recorded file that is
   not a weight and matches a pattern is replaced instead of stopping
   the pull. This holds for both kinds of change: a hub hash that
   differs from the recorded one, and a size mismatch when the hub
   publishes no hash.
2. Only matched files are replaced. A second changed file that is not a
   weight, in the same pull, and does not match any `--replace` pattern
   still stops the pull exactly as it does today.
3. A changed **weight** (`is_weight_file`: `.gguf`, `.safetensors`,
   `.bin`, `.pt`, `.pth`, widened by this spec to add `.onnx`,
   `.onnx_data`, `.h5`, `.msgpack`, `.ckpt`, `.ot`, then again after
   the review round to add `.llamafile`, `.ggml`, `.keras`, `.pdparams`,
   `.tflite`, `.mlmodel`, `.nemo`, `.npz`, `.engine` and the split
   shapes `*.gguf-split-*`, `*.gguf.partN[ofM]` and
   `*.safetensors.partN`; Brian, 2026-11-20) is never replaced.
   Weights are excluded **before** the doc check, so a weight with a doc
   stem (`README.bin`) is no longer reachable by `--refresh-docs`.
   Widening the list also makes the every-weight confirmation fire for
   the new suffixes. It stops the pull at exit
   5 whether or not a `--replace` pattern matches it, and when one does,
   the error says that `--replace` does not apply to weights.
   <!-- decided 2026-11-20 (see Implementation plan): a pattern that matches a changed weight is not
   refused up front at exit 2. The weight stop fires as today with one
   added clause. This keeps `--replace '*'` usable as "every changed
   file that is not a weight". -->
4. A `--replace` pattern that matches no file in the selection is a
   user error (exit 2, pattern echoed), the same typo guard as
   `remove --include`. A pattern that matches only **unchanged** files
   is not an error: nothing is replaced, and the pull proceeds as a
   normal re-pull.
   <!-- decided 2026-11-20 (see Implementation plan): matching nothing at all signals a typo; matching
   only unchanged files is a legitimate pre-emptive flag. -->
5. **The superseded copy is kept.** Before the new file moves into place,
   the archived file is renamed in the same directory to a dated name
   (`<name>.superseded-<YYYY-MM-DD>`, the date being the UTC date of the
   replacement). It stays locked (ADR 0001) and stays in the record,
   with its original `sha256`, `size`, `provenance`, and per-file
   `revision`. The record marks it as superseded. Putting the suffix at
   the end keeps it out of the globs runtimes use (`*.jinja`, `*.json`,
   `*.gguf`).
   <!-- decided 2026-11-20 (see Implementation plan): the exact name scheme and its collision rule are
   for /plan. Constraints: deterministic; dated; never overwrites an
   existing file (refuse, don't clobber); can never collide with a hub
   path in the same selection. A same-day second replacement of the
   same file is the collision case to design for. -->
   <!-- decided 2026-11-20 (see Implementation plan): how the record represents a superseded file
   (a status field on `FileEntry` versus a separate list on the
   artifact) is for /plan. Either way it is a record schema change, so
   expect a v5 bump, and a v4 tool reads a v5 record as newer, not
   corrupt, as #69 established. -->
6. A file that is recorded but **missing on disk** and has changed
   upstream is downloaded under `--replace` with no superseded copy,
   because there is nothing to keep, and the pull's output says so. The
   record does not claim a superseded copy that does not exist.
7. The new file is recorded at the pull's commit (per-file `revision`),
   while the other files keep their own revisions. `show` makes it
   visible that the artifact now mixes revisions for this file: the
   rendered file table gains a `Revision` column, and superseded rows
   are marked. This changes every `MODEL-RECORD.md` the next time its
   record is written (accepted, 2026-11-20).
8. **The stop for a file that is not a weight prints the command that
   resolves it**, as spec 0020 does for docs. Immediately below the
   error, on stderr, it prints the exact `pull` command: repo id,
   absolute archive path, one `--include` per pattern, and
   `--replace '<glob-escaped hub path>'`. It uses the same
   scrub-then-quote path (`_compose_pull_command`) and omits `--yes`.
   The error's way-out clause names `--replace` and says the old copy
   is kept. This line prints on every pull that hits the stop,
   including ones shaped inside `discover`.
9. `--refresh-docs` keeps the superseded doc the same way (criterion 5).
   Its plan-wide scope does not change.
10. `--plan` with `--replace` logs one line per replacement, naming the
    file and the dated name the old copy would get, and writes nothing.
    The composed command after a `--plan` stop omits `--plan`, as in
    spec 0020.
11. A crash at any point during a replacement leaves a state that
    `verify` reports (incomplete or invalid, plus one unrecorded file)
    and that a re-run of the same command finishes. Replacement never
    deletes anything, so the old bytes always survive, either at the
    original path or under the dated name. (The draft also promised
    "never a record naming a file that is not on disk". That does not
    hold: between the rename and the move, the record still names the
    original path. The plan's crash table covers it, and so does
    recovery at planning.)
    <!-- decided 2026-11-20 (see Implementation plan): ordering is rename-aside, then move-in, then
    record write, mirroring the existing rule that the record is
    written last. /plan confirms the crash window at each step. -->
12. **Upstream moved again after a crash** (Brian, 2026-11-20, review
    round). A re-run that finds an intermediate version in place (it
    matches neither the record nor the hub) and the recorded copy
    unrecorded at a dated name keeps the intermediate version as a
    second dated copy (`provenance` `hashed-locally`, `revision`
    unknown), then replaces it. With no such leftover, the file may be
    damage, and the pull still refuses at exit 5 pointing to `verify`.
13. **Names too long for a dated copy** (Brian, 2026-11-20, review
    round). When `<basename>.superseded-YYYY-MM-DD` would exceed 255
    bytes, the stop says no flag can replace the file, names the
    `remove --include` then `pull` route, and prints no command. It is
    a plain `PullIntegrityError`.
14. Downstream readers treat superseded copies consistently:
    - `verify` audits them (existence, size, hash) as recorded files,
      not as `unrecorded`.
    - `status` excludes them from `missing_checksums` but still counts
      their bytes in `total_size` (they are real bytes on disk).
    - `views` never makes them eligible.
    - `remove --include` can match them by their archived path.
    - The manifest covers them.

## Non-goals

- Replacing weights, under any flag. A changed weight is a different
  model and stays a hard stop with no override.
- Widening `is_doc_file`, or adding a separate rule for which files
  count as metadata, to decide what is replaceable. The human names
  the file; the tool does not judge which changes are safe
  (`0000-product.md` design stance).
- Deprecating or removing `--refresh-docs`. It may later be described
  as `--replace` over every doc, but its flag and scope stay.
- A `--replace` passthrough on `discover`. The composed command is the
  route, as in spec 0020.
- Pruning or expiring superseded copies. Deleting them is `remove`'s
  job.
- Listing every changed file in one stop. Planning still raises on the
  first conflict (see Notes).

## Notes

- **The composed command fixes only the first conflict.** Planning
  raises on the first change, so a repo where three files that are not
  weights changed takes three stop-and-paste rounds. Collecting every
  conflict before raising, so that one command fixes them all, is
  **out of scope** (Brian, 2026-11-20). Planning's control flow does
  not change. `docs/cli.md` says that the stop names one file at a
  time.
- **Interaction with `--revision` (spec 0024).** Rare, but reachable.
  `revision_guard.py` refuses a `--revision` pull into an artifact
  recorded at another commit, and it compares only `artifact.revision`.
  A default-branch pull that downloads one new file advances that value
  while an unselected changed file keeps its older per-file revision.
  After that, `--revision <new>` passes the guard and hits the
  replacement stop. (The planner's "they do not combine" was wrong; the
  review round reproduced the path, 2026-11-20.) A test pins that
  `--revision` plus `--replace` completes and that the stop's command
  replays `--revision <sha>`.
- **Closes from TODO.md:** "`--refresh-docs` discards the model card you
  archived" (Smaller items). The sibling item on long errors lengthens
  with this spec's extra way-out clause, so check the rendered width.
- **Files likely touched:** `pull_plan.py` (replaceable predicate, stop
  wording, superseded planning), `pull_transfer.py` (rename-aside),
  `records/schema.py` (superseded marking, schema bump),
  `cli/pull_cmd.py` (flag), `cli/resume_hint.py` (composer),
  the stop handler in `cli/pull_exec/`, `verify`, `status`/completeness,
  `views` eligibility, `docs/cli.md`, `docs/data-structures.md`. That
  is well over 5 files, so this is the full loop with `/plan`, and
  probably passes split the way spec 0026 was (flag and planning;
  rename-aside and record; downstream readers; docs).
- `pull.py` is near the 300-line cap (session 24 note); check before
  adding to it.

## External references

None. Every claim here is about this repo's own code, or comes from
the live error quoted above.

## Implementation plan

Planner output 2026-11-20, approved by Brian the same day with the
orchestrator's recommendations on its four open questions:

- **Weight list widened** (pass 0) to `.onnx`, `.onnx_data`, `.h5`,
  `.msgpack`, `.ckpt`, `.ot`. `.onnx_data` was added to the planner's
  list because it is the ONNX external-data file that holds the weights
  of large ONNX models.
- **The doc stop keeps suggesting `--refresh-docs`.** Spec 0020's
  wording is not reopened, apart from the added "archived copies are
  kept".
- **`show` gains a `Revision` column** (criterion 7). Every
  `MODEL-RECORD.md` changes the next time its record is written.
- **One PR** (Brian, 2026-11-20, revising the planned two). Planning's
  new stop wording names `--replace`, so a PR without pass 6 would
  have shipped a stop pointing at a flag that did not exist yet.

**Record representation.** A superseded copy stays in `artifact.files`
as a `FileEntry` with new fields:

- `superseded_from: str | None` (the path it used to occupy, checked by
  the path validator) and `superseded_on: date | None` (UTC). Both or
  neither, and `superseded_from != path`.
- An `is_superseded` property.
- `RECORD_SCHEMA_VERSION = 5`.

Keeping the entry in the existing list means `verify`, `write_manifest`,
`unrecorded_files`, `remove` and `migrate` cover it with no code change.
It also means a v4 tool loads the record (`extra="allow"`) and flags the
newer schema.

**Naming.**

- The old copy becomes `<basename>.superseded-YYYY-MM-DD`; if that is
  taken, `.2`, `.3`, and so on. "Taken" is checked casefolded against
  recorded paths, selection targets, and `lexists` on disk.
- The name and date are fixed at planning and carried in
  `PlannedDownload`, so `--plan` shows the real name.
- At move time `lexists` is checked again; a file found there is
  refused at exit 5, never overwritten.
- A hub target path equal to a recorded superseded path is refused
  (exit 2), as is a dated name over 255 bytes (exit 2).

**Crash ordering.** Every download is staged and hashed first. Then,
for each file: rename the old copy aside (`rename_locked`), move the new
file in, re-lock. The record is written last. No step deletes anything.

Re-runs recover at planning. A matched conflict's on-disk state is
classified as one of:

- **absent:** recover a leftover dated copy if one is on disk;
  otherwise download with no copy to keep.
- **matches the record:** a normal replacement.
- **matches the hub:** record it without downloading, and recover the
  dated copy.
- **matches neither:** refuse at exit 5 and point to `verify`.

The check hashes only when sizes are equal. Recovered copies go in
`PullPlan.recovered`, never in `adopted`, so the 0026 progress meter's
reused credit is not inflated.

**Stop wording: three branches.**

- **Weight:** no flag replaces it. When a pattern matched, add
  "(--replace does not apply to weights)".
- **Doc:** `PullDocRefreshError` plus the existing hint, now saying the
  archived copies are kept.
- **Anything else:** a new `PullReplaceableError(PullIntegrityError)`
  carrying `hub_path`. This is a deliberate break from spec 0020's
  type-only carrier, because only planning knows which file conflicted.
  Its hint is composed by `compose_replace_hint` (`glob.escape`, then
  scrub, then quote; nothing is printed if scrubbing changes the path).
- The Ctrl-C resume hint and the doc hint replay any `--replace` the
  run already had.

**Passes.** `/test-first` runs before every pass that changes behavior.
Mutation-prove every reader guard.

0. Refactor and widen: make `is_weight_file` public with the widened
   suffixes; move `derive_artifact_provenance` into
   `records/provenance.py`.
1. Schema v5 fields and validator.
2. `supersede.py` (naming, collisions, name length, `utc_today`, scan
   for leftover copies) and `file_locks.rename_locked`.
3. Planning: `pull_replace.py` (exclude weights first, check that each
   pattern matches something, the three-way stop, classification and
   recovery), plus `pull_plan`, `pull_prepare`, `pull`, and the
   carrier.
4. Transfer: rename-aside in `pull_transfer`, and `pull.py` folds in
   recovered entries. `--refresh-docs` keeps the old copy from here on.
5. Readers: `archive.missing_checksums` skips superseded entries;
   `render.py` gets the Revision column and the superseded marker.
   Tests cover verify, manifest, status, views, remove, show and the
   picker. **End of PR 1.**
6. CLI: the `--replace` flag, the composers, hint dispatch, the report
   marker, and threading through `flow` and `plan_run`.
7. Docs (`docs/cli.md`, `docs/data-structures.md`) and close-out.
   Measure the new stop's rendered width at 80 columns.

**Watch the line counts.**

- `records/schema.py` is at 282 lines; pass 0 frees room.
- `pull.py` (283) and `cli/pull_exec/flow.py` (282) each need a split
  if they go past 300.
- Do not touch `archive_status.py` (296), `views/ollama.py` (339), or
  `listing/rows.py` (297).

