# 0041 — Shard-Set Coverage

**Status:** shipped (PR #110)
**Last updated:** 2026-12-18
**Depends on:** 0014, 0036

Source: GitHub issue #108.

## Goal

`status` and `verify` answer one question today: are the files this
record names present and intact? A record holding 8 of a quant's 9 shards
therefore reads `ok` / `complete`, which is easy to misread as "this quant
can be restored". This spec reports three facts separately:

1. **Record integrity**, unchanged.
2. **Shard coverage**: does each sharded weight set in the record hold
   every shard it needs, and how does the tool know?
3. **Acquisition scope**: was this a whole-repo pull or a selection?

Coverage is derived offline from what is already archived. A gap is an
advisory: it never changes an integrity state or an exit code.

Letting the owner record why a gap is deliberate was in the first draft and
is deferred (D2).

## Success criteria

### Deriving coverage

1. **One function, no network, no migration.** Coverage is computed from a
   record's file list plus at most one bounded metadata read per set.
   `status`, `show` and `verify` call the same function. Superseded copies
   (spec 0027) are ignored. "Archived" here means named by the record; a
   recorded shard missing on disk stays an integrity failure and is not
   also a coverage gap. Metadata reads are bounded at 64 MiB per file.
   `inventory()` still opens no payload; the three commands do the reads.
2. **Safetensors.** When a record holds `*.safetensors.index.json`, the
   distinct file names in its `weight_map`, relative to the index's own
   directory, are the required set. Source: `safetensors-index`. Shards an
   index names are not also grouped by file name. Each index is its own
   set, named by the index's path, so a diffusers repo with several
   component folders gets several. An index with none of its shards archived
   is not a set: pulling no weights is a choice, not a gap.
3. **GGUF.** For a `.gguf` shard set, the required count is `split.count`
   from one archived shard's header. Source: `gguf-split-count`. A shard
   other than the first is preferred: those carry the key in their first
   bytes, while the first shard holds it after the whole tokenizer
   (measured: byte 69 against byte 5,762,837).
4. **Fallback.** With no usable metadata, the `-of-NNNNN` total is used.
   Source: `filename`; wherever such a set is printed it says
   `filename-derived`. Metadata that exists but cannot be used (unreadable, malformed, over the
   size bound, a `weight_map` path that leaves the directory) falls back
   the same way and says why. It never fails the command. Sets found by name are called `<dir>/<prefix>-*<ext>`, so equal
   names in two folders stay apart.
   - GGUF names with different totals are different sets (D6), called
     `<dir>/<prefix>-*-of-NNNNN.gguf` when one prefix has several.
   - Safetensors names that disagree on the total stay one set: the largest
     total is used and the disagreement is stated.
   - `archived` counts distinct shard numbers inside the set's range, so it
     never exceeds the required count.
   - A `split.count` of 0 is treated as absent: llama.cpp leaves 0 in a
     merged file.
   - A total above 65,536 (`split.count` is a `uint16`) is not believed: the
     set is `unrecognized` with a note, since every missing shard is listed.
5. **Unrecognized names.** A file whose name has the shard shape but whose
   extension is not `.gguf` or `.safetensors` reports `not counted: <ext> is
   not a shard format this tool reads`, with no count and no completeness
   claim. A set whose total is not believable gives that as its reason
   instead (wording revised in 0.7.3, issue #114).
6. **The issue's five fixtures**, as records with small synthetic payloads:

   | Fixture | Result |
   | --- | --- |
   | DeepSeek `UD-Q8_K_XL`, shard 8 absent | partial, 8/9, missing 8, `gguf-split-count` |
   | Maya `IQ1_S`, shards 1-3 absent | partial, 2/5, missing 1-3, `gguf-split-count` |
   | dealignai EXL3, 44 files `-of-00044` and 2 `-of-00048` | complete, 46/46, `safetensors-index`, no advisory |
   | GLM `UD-IQ4_XS` `.gguf_file`, 1 present | not counted: not a shard format |
   | GLM `UD-Q4_K_XL` `.gguf_file`, 1 present | not counted: not a shard format |

### Showing it

7. **`status`** appends to the completeness cell, only when there is
   something to say: `ok · 8/9`, `ok · 8/9 filename-derived`, `ok · 1
   uncounted shard set`. With several such sets it counts them by state
   (`ok · 1 partial, 1 uncounted shard sets`), and when one is uncounted it
   counts the complete sets too (`ok · 3 complete, 2 uncounted shard sets`;
   0.7.3, issue #114). The suffix also follows a
   cell that is not `ok`. A model whose sets are all complete prints exactly
   what it prints today.
8. **`show`** adds a `Shard sets:` block with one line per set: name,
   count, source and missing shards. Complete sets are listed too. A record
   with no shard set prints no block.
9. **`verify` and `verify --quick`** print one `advisory:` line per partial
   or unrecognized set, and for a set that counts as complete while its file
   names contradict that count (D7). Any other complete set prints nothing.
   States, totals and exit codes are unchanged.
10. **Produced versions** get the same derivation in all three commands.

### Acquisition scope

11. Scope is recorded per artifact (record schema 8) with the commit it was
    recorded at, as `acquisition_scope: {"scope", "revision"}` or null for
    unknown. It appears in `model-record.json` and `--json` only.
    - `whole-repo` is recorded only on an artifact that itself holds every
      file of the repo (D9); otherwise its scope stays as it was.
    - A `pull --whole-repo` that archives every file records `whole-repo`.
      One that finds everything already archived records it too, once, and
      says so; repeating it writes nothing.
    - The first `--include` pull of a new artifact records `selective`.
    - A later selective pull never downgrades `whole-repo`.
    - A capped pull that deferred files (spec 0029) is not whole until a pull
      completes it.
    - Records from before this spec read `unknown` until a whole-repo pull
      completes. Existing records are not rewritten otherwise.
    - `remove` deleting some of a `whole-repo` artifact's files resets it to
      `unknown`: the record must not claim a whole repo that is gone.
      Removing only superseded copies does not: the live files are all there.
    - A new artifact from a capped whole-repo pull that deferred files reads
      `unknown`. A produced artifact has no scope (`not-applicable`).

### Machine-readable output

12. **`status`, `show` and `verify` gain `--json`** in every form they
    accept (`show` with a URL or `@` id, `status --engines`, `verify
    --staging`): the ADR 0005 envelope, with the same exit codes as without
    it. None of the three has it today; this is the retrofit already queued
    in TODO.md. Each model carries separate fields: `integrity`,
    `shard_sets` (each with `name`, `state`, `source`, `required`,
    `archived`, `missing`, and `note` for a fallback's reason) and
    `acquisition_scope` (one entry per artifact).
    `verify --json` also carries its source, pairing and produced-version
    results, so no finding exists only in prose. `status --json` reports
    `integrity` as `not-checked`: it reads records and never checks payload;
    so does `show --json`. `missing` always lists file names (text output
    shows shard numbers). Record-level facts such as a missing license are a
    separate `record_problems` list, never part of `integrity`.
13. Human output without `--json` is unchanged except for criteria 7-9 and
    the new line in criterion 11. The spec 0040 golden tests keep passing
    unmodified.
14. **Docs and version.** `docs/cli.md`, `docs/data-structures.md` and the
    README are updated. Version 0.7.0, because the record schema changes.
    The docs say to upgrade every host sharing an archive before running any
    0.7.0 command that changes it, `pull` included. An older host's `remove`
    does not reset a `whole-repo` scope, so the record would keep a false
    claim. An older host also reports a version admitted by 0.7.0 as newer and not
    checked, so its `verify` exits 1 (3 when another version uses it as an
    input), and its `admit` skips the version when looking for a match, so a
    repeated admission there can write a duplicate version.

### JSON fields (criterion 12)

Every key below is always present. `null` means the value is not known or
was not asked for; an empty list means it was read and there is none. Ids are
full, sizes integer bytes, times ISO-8601 UTC. Paths are absolute, except a
file inside a model or version directory, which is relative to it as the
record names it (`missing`, `unhashed`, `unrecorded`, a problem's `path`).
Schemas:
`llm-preserver.status/1`, `.show/1`, `.verify/1`. `data` is `{}` on a stop,
except where named.

**Shared values**

- `shard_sets`: list of `{name, state, source, required, archived, missing,
  names_disagree, note}`, or null when no record could be read. `state` is
  `complete`, `partial` or `unrecognized`; `source` is `safetensors-index`,
  `gguf-split-count`, `filename` or null.
- `acquisition_scope`: one `{format, quantization, source_repo, scope,
  revision}` per artifact in record order, or null when no record could be
  read. `scope` is `whole-repo`, `selective`, `unknown` or `not-applicable`
  (a produced version). `revision` is the commit the scope was recorded at,
  null for the last two.
- `record_problems`: list of `no-record`, `record-unreadable`,
  `newer-record-schema`, `no-license`, `missing-checksums`.
- **pairing entry**: the same object `pair list --json` gives (`path`,
  `model_id`, `id`, `state`, `closure_incomplete`, `tests`, `pairing`, and
  `error` when unreadable).
- `notes`: list of the one-line warnings the human output would print.

**`status`** `data`: `archive`, `models`, `engine_sources`,
`engine_sources_error`, `notes`.

- `models` (null under `--engines`): hub models by id, then produced versions.
  Each: `model_id` (`OWNER/REPO` or `@NAMESPACE/NAME`), `version` (null for a
  hub model), `path`, `formats`, `roles`, `total_size_bytes`, `base_model`,
  `base_model_archived`, `integrity` (`not-checked`), `record_problems`,
  `shard_sets`, `acquisition_scope`, `pairing`. Values that come from the record
  are null when it could not be read. `base_model_archived` is null when no
  base is declared.
- `pairing`: `{state, latest, proven}`. `state` is the latest pairing's
  `proven` or `recorded`, or `unpaired`, `unknown`, `newer`. `latest` is
  `{model_id, id, state, closure_incomplete, tests}` or null. `proven` is the
  newest proven pairing's `{model_id, id}` or null.
- `engine_sources` (null under `--models`, and when it cannot be listed, with
  the reason in `engine_sources_error`): each `url`, `path`, `missing`,
  `size_bytes` (null when missing), `last_synced_at`, `sync_failed_at`,
  `pin_count`, `pairing_count` (null when pairings could not be read).

**`show`** `data` starts with `kind` and `archive`, and ends with `notes`.

- `kind: "model"`: `model_id`, `path`, `integrity`, `record_problems`, `record`
  (the model record as read; its own `record_schema_version` versions it),
  `shard_sets`, `acquisition_scope`, `derived_models` (ids), `pairings` (pairing
  entries; null when `pairings/` cannot be read).
- `kind: "produced"`: `model_id`, `versions`, `unread_pairings`. Each version:
  `version`, `path`, `state` (`readable`, `newer`, `unreadable`), `error`,
  `integrity`, `record_problems`, `record`, `recipe_sha256`, `recipe`,
  `lineage`, `shard_sets`, `acquisition_scope`, `pairings`. `record`,
  `recipe_sha256`, `recipe` and `lineage` are null for a version that is not
  readable. The three record facts are what `status` gives (D14).
- `record` and `recipe` come out as stored, except that a login in front of a
  URL's host becomes `***` (D11).
- `lineage`: `verdict` (`unbroken`, `not-hub-verified`, `not-fully-checked`,
  `broken`), `steps`, `roots`, `unverified_roots` (both lists of
  `OWNER/REPO/PATH`), `problems` and `unchecked` (the shown version's own
  findings), `inputs`. Each input:
  `kind` (`hub`, `produced`), `model_id`, `version`, `path`, `hub_verified`
  (null for a produced input or a failed check), `provenance` (the record's
  word for a hub input's bytes: `verified`, `hashed-locally`, `unverified`;
  null when it has none, and whenever `hub_verified` is null), `problems`,
  `unchecked`, `notes`, `see_above`, `inputs`.
- When `pairings/` cannot be read, every `pairings`, `unread_pairings` and
  `unpinned_commits` in `show` is null.
- `kind: "source"`: `url`, `path`, `missing`, `size_bytes`, `size_error`,
  `added_at`, `last_synced_at`, `last_sync_failure`, `pins`,
  `unpinned_commits`. Each pin is the stored pin plus `pairings`; each
  unpinned commit is `{sha, pairings}`. A pairing there is `{model_id, id,
  role, state, closure_incomplete}` with `role` `engine` or `dependency`.

**`verify`** `data`: `archive`, `mode` (`full`, `quick`, `staging`), `repo`,
`finished`, `manifests_not_rewritten`, `models`, `produced`, `engine_sources`,
`pairings`, `abandoned_downloads`, `notes`.

- `finished` is false when the run was interrupted or hit a disk error; what
  was checked before that is still in `data`.
- `models`: each `model_id`, `path`, `integrity` (`valid`, `complete`,
  `incomplete`, `invalid`, `no-record`, `record-unreadable`), `layout`,
  `offending_repo`, `problems` (`{path, detail}`), `unhashed`, `unrecorded`,
  `manifest_regenerated`, `manifest_error`, `record_problems`, `shard_sets`,
  `acquisition_scope`.
- `produced`, `engine_sources` and `pairings` are null when the section did not
  run (nothing archived, or out of `--repo`'s scope); `models` is null under
  `--repo @NAMESPACE/NAME`. Otherwise each has `error` (why the section could
  not be checked, with its other keys null, else null) and:
  - `produced`: `versions`, `strays`, `os_metadata`. Each version: `model_id`,
    `version`, `path`, `integrity`, `problems`, `unchecked`, `notes`,
    `record_problems`, `shard_sets`, `acquisition_scope`; the last three are
    what `status` gives (D14).
  - `engine_sources`: `sources`, `undeclared`. Each source: `url`, `path`,
    `integrity`, `pin_count`, `problems` (`{pin, detail}`), `unchecked`,
    `unrecorded_pins`, `partial_pins` (`{sha, unresolved_count}`).
  - `pairings`: `pairings`, each `model_id`, `id`, `path`, `integrity`,
    `problems`, `unchecked`, `closure_incomplete`, `notes`.
  - A version's or pairing's `problems` are `{path, detail}` (D13). `path` is
    the version's own file, relative to it; or the file a recipe or pairing
    pins (`OWNER/REPO/PATH`, `@NAMESPACE/NAME/v<N>/PATH`); or null when no file
    is involved. A source's are `{pin, detail}`.
  - `integrity` in these three is the first that applies of `newer`,
    `problems`, `not-fully-checked`, `complete` (a version or source under
    `--quick`, D12) and `intact`.
- Under `--quick`, `notes` says what was skipped.
- `abandoned_downloads`: each `model_id`, `path`, `total_bytes`, `file_count`;
  null when `.staging/` cannot be read. Under `--staging`, `models` and the three
  sections are null.

**Stops.** An unknown `--repo` (exit 2) carries `known_ids` in `data`:
hub models and produced ids, or the staged ids under `--staging`.

**`next`** holds each recovery command the human output names: `sources pin`
for an unrecorded pin, `migrate ARCHIVE --plan` for an unmigrated layout,
`verify ARCHIVE --staging` for abandoned downloads (not under `--staging`),
and `sources add URL ARCHIVE` for a URL that is not declared.

**stderr** under `--json` holds only JSON lines: `model-start` (`model_id`,
`file_count`, `recorded_bytes`; a produced version
reads `@NAMESPACE/NAME v<N>`) and `file-start` (`path`, `size_bytes`) while
`verify` runs, `manifest-not-refreshed` (`model_id`, `error`), and `note`
(`message`) when `--model` is used.

## Non-goals

- Failing `verify`, or a nonzero exit, because a set is partial.
- Contacting the hub, or comparing with the upstream tree. `pull` keeps its
  own tree-based incomplete-set advisory.
- Recording, or guessing, that a gap is deliberate (D2). A deliberate gap
  keeps its advisory.
- Sharded PyTorch `.bin` sets: they report as unrecognized for now.
- A weight set with no shard-shaped names and no index, such as a lone
  GGUF split that was renamed.
- `--json` on `pull`, which stays queued in TODO.md.
- The issue's related items: unpaired endpoints, unarchived service
  dependencies, missing license metadata.

## Decisions

Settled by Brian on 2026-12-18. D2 and D5 were revised after the first plan.

- **D1 — One spec, three passes** on one branch: (a) derivation and text
  output, (b) acquisition scope, (c) `--json` on `status`, `show` and
  `verify`.
- **D2 — Acknowledging a gap is deferred.** The draft had `gap add` and
  `gap remove`, storing a reason in the model record. A scan of the owner's
  archive found 2 partial sets out of 73, and one of those was being
  completed the same day, so the commands would serve one record. The design
  is kept in TODO.md. Cost: that record shows its count on every audit, and
  issue #108's acknowledgement criterion is not met by this spec.
- **D3 — `status` may open payload files**, one metadata read per set:
  about 4 KiB for most GGUF sets, the whole index for safetensors (14 MB
  for the dealignai one). Names alone would make `status` warn falsely
  about that record.
- **D4 — New pulls record acquisition scope** (criterion 11). Otherwise
  the field reads `unknown` forever.
- **D5 — A whole-repo re-pull of a complete archive records the scope**,
  once. It wrote nothing before (spec 0014), so an archive that was already
  complete could never have left `unknown`.
- **D6 — GGUF totals tell sets apart** (from review). llama.cpp writes the
  split count into every name, so two totals mean two splits. Merged, a whole
  old split and 2 of 3 of its re-split read as one complete set. Safetensors
  names stay merged: real repos mix totals within one set.
- **D7 — `verify` mentions a complete set whose names disagree** with the
  count: several totals, a header that says otherwise, or a shard number past
  the total. `status` still says `ok`, to keep its column short.
- **D8 — The 65,536 limit is per set**, not per model. A contrived model of
  200 one-shard sets took 1.2 GB of memory; accepted, since only a
  deliberately odd repo does that.
- **D9 — An artifact must hold the whole repo itself** to be called
  `whole-repo` (from review). Planning skips a file that any artifact of the
  record holds, so a pull can succeed while its own artifact has only the new
  files. Cost: a repo split over two artifacts stays `unknown`.
- **D10 — The scope's commit means "when recorded"**, not "these exact bytes
  are archived". A file can be replaced later, and a file the hub publishes
  no hash for is matched by size. Each file keeps its own commit and hash.
- **D11 — A stored recipe or record is scrubbed narrowly** (D11 to D15: Brian,
  2026-12-18, from the pass 3 review). The broad userinfo rule turned
  `git+https://host/o/r.git@<commit>` into another command. Inside `record`
  and `recipe` only a login before the host is replaced. A malformed login
  containing `/` would show, as it does in the text output. Every other string
  keeps the broad rule.
- **D12 — `--quick` never says `intact`** for a version or an engine source,
  whose bytes it did not read. It says `complete`, as for a hub model. A
  pairing check reads no payload either way, so `intact` stands.
- **D13 — A problem is always an object** with a `detail`.
- **D14 — `status`, `show` and `verify` give a version the same record facts**,
  a newer or unreadable one included. `status` does not read recipes, so it
  does not say that a recipe needs a newer tool.
- **D15 — A lineage input carries its `provenance`**, the reason a root is not
  hub-verified.

## External references

All retrieved 2026-12-18.

- **GGUF header layout and value types:** ggml `docs/gguf.md`,
  https://raw.githubusercontent.com/ggml-org/ggml/master/docs/gguf.md
  (MIT). Magic `GGUF`, `uint32` version, `uint64` tensor and key counts,
  length-prefixed strings, value type numbers 0-12, little-endian unless
  stated otherwise.
- **GGUF split keys:** llama.cpp (MIT),
  https://raw.githubusercontent.com/ggml-org/llama.cpp/master/tools/gguf-split/gguf-split.cpp
  and `src/llama-arch.cpp`. `split.no` (0-based) and `split.count` are
  `uint16`; every shard carries them; only the first carries the model
  metadata. The GGUF document does not list these keys.
- **GGUF shard names:** `SPLIT_PATH_FORMAT = "%s-%05d-of-%05d.gguf"`,
  https://raw.githubusercontent.com/ggml-org/llama.cpp/master/src/llama.cpp
  (MIT).
- **Sharded safetensors index:**
  https://huggingface.co/docs/transformers/main/en/big_models (Apache-2.0):
  `weight_map` maps each parameter to the shard file holding it. The loader
  joins those names to the index's own folder and refuses names that leave
  it: `get_checkpoint_shard_files` in
  https://raw.githubusercontent.com/huggingface/transformers/main/src/transformers/utils/hub.py
  (Apache-2.0).
- **Independent fixtures (empirical):** headers read from
  `unsloth/DeepSeek-V4.1-Flash-1214-GGUF` `UD-Q8_K_XL` shards 1 and 2
  (`split.count` = 9 in both, at bytes 5,762,837 and 69), and the index of
  `dealignai/DeepSeek-V4.1-Flash-1017-EXL3-3.5bpw-UNCENSORED` (13,953,459
  bytes, 46 distinct files: 44 named `-of-00044`, 2 named `-of-00048`).
  Tests build small files of the same shape and copy no model data.

## Sketch

A new `coverage/` package: a bounded GGUF key reader, an index reader, and
a pure function from a record to a list of shard sets. Both readers take
untrusted hub files, so they bound bytes read, string lengths and key
counts. `shard_sets.SHARD_RE` stays the one definition of a shard name.
`verify`, `status` and `show` each build one result object, rendered as
text or as the existing `envelope.CommandResult`. New tests pin that
today's text does not change.

## Approved implementation plan

**Approved:** 2026-12-18. The one open decision (step 11) was settled as
recommended: a partial `remove` resets a `whole-repo` scope to `unknown`. The
planner's read-back assumptions were accepted. Headings are demoted to nest
here; the text is otherwise verbatim.

### Plan: Shard-Set Coverage (spec 0041)

Paths are relative to the repo root. Nothing was run; findings come from reading code.

**One decision blocks step 11 only:** does a partial `remove` clear a `whole-repo` scope? Pass (a) can start without it.

#### Spec read-back
`status`, `show` and `verify` should report three things separately: whether recorded files are intact (as today), whether each sharded weight set has all its shards and how the tool knows, and whether the artifact came from a whole-repo pull or a selection. Coverage is worked out offline from the safetensors index, else the GGUF header, else file names. A gap is only an advisory. New pulls store the scope in record schema 8, and the three commands gain `--json`.

- Gap: scope after `remove --include` deletes files from a `whole-repo` artifact. **[DECISION NEEDED]**, step 11. Recommended: reset that artifact to `unknown`.
- Gap: the type of `missing` in JSON (shard numbers for GGUF, file names for an index). Assumed: always file names. Text output shows numbers.
- Gap: `integrity` in `show --json`; only `status` is defined. Assumed: `not-checked` there too.
- Gap: where JSON puts `no license` and similar cells once `integrity` is `not-checked`. Assumed: a separate `record_problems` list.
- Gap: scope of a *new* artifact from a capped whole-repo pull that deferred files. Assumed: `unknown`, until a later `--whole-repo` run completes it.
- Gap: scope of produced artifacts. Assumed: null in the record, `not-applicable` in JSON.
- Gap: a whole-repo no-op at a newer commit when scope is already `whole-repo`. Assumed: no write ("once").
- Gap: the one metadata read fails. Assumed: no second shard is tried; use the filename fallback plus a note. Missing files are skipped when choosing the shard.
- Gap: an unusable index. Assumed: the note goes on the name-based sets in its folder; with no shard-shaped names there, no set is reported.
- Gap: JSON `message` for `status` and `show`, which have no summary line today. Assumed: JSON-only text.
- Gap: zero-based shard names. Assumed: if index 0 is archived, the range is 0 to N-1.

#### Criteria that are harder or wrong as written
1. **Criterion 14 understates the older-host effect.** A 0.6.x host's `verify` exits 1 for the newer version alone, but 3 when another version uses it as an input (`verify_cmd/produced.py`). Its `admit` also skips versions it cannot read while matching (`versions_with_identity`), so repeating an admission there can write a **duplicate version**. Docs should state both.
2. **Criterion 12 cannot reuse `sources_cmd/output.py::run_command` as is.** It prefixes failures with `error:`, which `verify` does not do on exit 5, and maps `OSError` to exit 3. `fail()` and the `reject_unknown_*` helpers also print plain text before raising, so `--json` needs its own boundary.
3. **Criterion 11's "says so" needs a third no-op outcome.** Today's line, "recorded the metadata you passed", would be false.
4. **Criterion 1:** `inventory()` drops the record and directory, so `ModelSummary` must carry both or `status` loads every record twice.

#### Files to touch

**Pass (a)**
- `src/llm_preserver/coverage/` (new) — models, bounded GGUF reader, index reader, derivation
- `src/llm_preserver/cli/shard_text.py` (new) — status suffix, `Shard sets:` lines, `advisory:` lines
- `src/llm_preserver/archive.py` — `ModelSummary` gains `record` and `model_dir` (`compare=False`)
- `src/llm_preserver/cli/archive_cmds.py`, `cli/show_cmd.py`, `cli/show_produced.py`
- `src/llm_preserver/verify/{models,core,produced}.py`, `cli/verify_cmd/{render,produced}.py`

**Pass (b)**
- `src/llm_preserver/records/schema.py`, `records/__init__.py` — nullable scope + commit on `ArtifactEntry`; schema 8
- `src/llm_preserver/pull_noop.py` (new) — `_apply_metadata_only` moved out of `pull.py`
- `src/llm_preserver/{pull,pull_prepare,pull_record}.py`, `cli/pull_exec/{callbacks,outcome,flow}.py`
- `src/llm_preserver/remove/execute.py` — only if the decision is yes

**Pass (c)**
- `src/llm_preserver/cli/read_result.py` (new) — failure type and text/JSON boundary
- `src/llm_preserver/cli/{status_json,show_json}.py`, `cli/verify_cmd/{json_report,staging}.py` (new)
- `src/llm_preserver/cli/{archive_cmds,show_cmd,show_produced,show_source,model_errors,repo_option}.py`, `cli/verify_cmd/{command,produced,sources,pairings,progress}.py`

**Docs and version**
- `docs/cli.md` — including the claims that `status` reads no payload file, and "`show` has no `--json` yet"
- `docs/data-structures.md`, `README.md`, `TODO.md`, `AGENTS.md`, `docs/session-notes.md`, `docs/specs/README.md`
- `pyproject.toml` and `uv.lock` — 0.6.1 to 0.7.0

**Existing tests affected (test-first does these)**
- `tests/test_records_v7.py` — retarget the two `== 7` asserts to `RECORD_SCHEMA_VERSION`, as the v3-v6 files do.
- `tests/test_pull_noop_metadata.py::test_reasserting_an_identical_claim_writes_nothing` — retarget. It patches `llm_preserver.pull.save_record`; after the move it would **pass without testing anything**.
- `tests/test_cli_show_produced.py`, `tests/test_cli_verify_sources.py` — docstrings say there is no `--json`.
- Nothing to delete. `tests/test_cli_reads_golden.py` stays unmodified; its fixtures have no shard names.

**Near the 300-line cap**
- `pull.py` 299, `flow.py` 298. Extract before adding.
- `status_sources.py` 269: add nothing. `pull_prepare.py` 251, `schema.py` 237, `archive.py` 234, `verify_cmd/command.py` 233.
- Tests already over: `test_verify.py` 320, `test_cli_verify.py` 305, `test_cli_verify_edges.py` 301. New tests go in new files.

#### Order of operations

##### Pass (a): derivation and text
Reuses `shard_sets.SHARD_RE`, `FileEntry.is_superseded`, `remove.models.escapes_model_dir` (lift it if the import cycles), `summarize_model_dir`, `_completeness`, `IndexedVersion.record`/`.path`, `_verify_model`, `clean_text`.

1. Failing tests: `tests/test_coverage_gguf.py` (DeepSeek and Maya fixtures; non-first shard preferred; byte, string and key bounds) and one `status` wiring test.
2. Implement the GGUF reader, the derivation and the `status` suffix. This is the first runnable slice.
3. Tests, then code, for the rest of the derivation:
   - `tests/test_coverage_index.py`: dealignai 46/46; several indexes; none archived; path escape; malformed; oversize.
   - `tests/test_coverage_names.py`: fallback and its reason; disagreeing totals; both GLM fixtures; superseded copies; same name in two folders.
4. `show` block, then `verify` advisories, for hub and produced records. One wiring test per command and record kind, plus one proving a partial set leaves state, totals and exit code unchanged with and without `--quick`.

**Must not change:** `inventory()` opens no payload; all-complete models print today's text; pull's tree-based advisory and file listing.
**Checkpoint:** gate, review, then a live `status` on the real archive.

##### Pass (b): acquisition scope
Reuses `update_record`, `write_manifest` then `save_record` (manifest first), `PullPreparation.select_all`/`.deferred`, the `PullCallbacks` seams.

5. Move `_apply_metadata_only` to `pull_noop.py` with no behavior change; retarget its test.
6. Failing tests: `tests/test_records_v8.py` (schema 8, explicit null, v7 loads) and `tests/test_pull_scope.py` (each criterion 11 rule once).
7. Add the field. Derive scope once on `PullPreparation`: whole only if `select_all` and nothing deferred. Apply it in `update_record`; `selective` only when the artifact is created.
8. Record on a whole-repo no-op through a new seam and final line. If the matching artifact is absent, write nothing.
9. CLI test: the line prints once; the repeat leaves the record bytes identical.
10. Confirm `sha256sum`-style manifest agreement after a scope-only write.
11. **[DECISION NEEDED]** Partial `remove` and scope. If yes: one test, and a change in `_survivor_record`.

**Must not change:** selective no-ops write nothing; `on_metadata_only` keeps its signature; `MODEL-RECORD.md` and `show` text do not mention scope; the archive marker stays at 4.
**Checkpoint:** gate and review.

##### Pass (c): `--json`
Reuses `envelope.CommandResult`, `NextCommand`, `event_line`, `JsonOption`, and the existing reports (`VerifyReport`, `ProducedReport`, `SourcesReport`, `PairingsReport`, `LineageNode`).

12. Failing tests for `status --json`, including `--models` and `--engines`: field names, one stdout document, same exit code.
13. Build the boundary and ship `status --json` end to end.
14. `show --json` for model, URL and `@` id, including failures (unknown id, refused URL).
15. Split each `verify` section into "compute report and exit code" and "print", keeping human streaming. Then add `verify --json` and `--staging --json`.
    - Tests: drift exit 5; a source, pairing and produced finding each present as data; unknown `--repo`; Ctrl-C gives one envelope at 130.
    - The `sources pin` command now printed in prose goes in `next`.
    - Under `--json`, stderr carries JSON lines only (progress, the `--model` note, manifest warnings).
16. Docs, version, TODO cleanup (drop the `show` item; narrow the reporting item to `pull`), close-out.

**Must not change:** human text, stream choice and exit codes, pinned by the golden and existing CLI tests.
**Checkpoint:** gate, review, adversarial review.

#### Risks / open questions
- **Public field names.** ADR 0005 makes every JSON field a promise. Approve the `missing` and `record_problems` assumptions before pass (c).
- **Untrusted input.** Both readers parse hub files: refuse symlinks, bound everything, never raise into the command.
- **Network shares.** `status` goes from records only to one read per set, up to 14 MB for a large index (accepted in D3).
- **Size.** This is well over the five-file limit. Approving the plan covers it, but each pass's commit still needs its own approval.
- **Issue #108 is only partly met** (D2), so the PR body should say `Part of #108`, not `Closes`.

#### Out of scope (won't touch)
- `gap add` / `gap remove`, or any record of why a gap exists
- Hub access, or changes to `pull`'s advisory or `pull --json`
- `.bin` set support beyond "unrecognized"
- Back-filling scope in existing records, or `migrate`
- The archive marker, recipe schema and pairing schema
