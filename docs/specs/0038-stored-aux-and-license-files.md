# 0038 — Stored Auxiliary Inputs and License Files for Produced Versions

**Status:** shipped (PR #100)
**Last updated:** 2026-12-13
**Depends on:** 0036, 0037

> **Superseded in 0.5.1:** stored aux copies live under
> `recipe/auxiliary/`, not `recipe/aux/` as written below. `aux` is a
> reserved Windows device name that an SMB share lists under a mangled
> name, which `verify` read as drift.

## Goal

Finish ADR 0006 rules 3 and 6 for `admit` (spec 0036). Today an
auxiliary input (an imatrix, a calibration set) is recorded by hash
only, and a produced version names its inputs' licenses without
carrying their license files. After this spec:

- the owner can choose to store a copy of any auxiliary input inside
  the version (rule 3: "hashed always and stored by choice");
- every version carries copies of its input models' archived license
  files, so the terms travel with the derivative even if the input
  model is later removed from view (rule 6: "the artifact's directory
  carries their license files").

Both change `recipe.json`, so they share one recipe schema bump
(schema 2). Before that bump, the recipe identity projection that
makes an identical re-admission a no-op (spec 0036 criterion 13) stops
counting `schema_version`, `min_reader_version`, and the copied
license files, or every re-admission after the upgrade would write a
duplicate version.

The spec also fixes the TODO Hardening item "A recipe input from a
newer version reads intact": `verify` reports such an input as not
fully checked (exit 3), as spec 0037 did for a pairing's produced file.

The lineage walk in `show` (ADR 0006 rule 5) moves to spec 0039, and
`views` for produced versions to spec 0040.

## Success criteria

1. **Identity ignores format bookkeeping.** The recipe identity
   (`identity_sha256`) drops `schema_version`, `min_reader_version`,
   `licenses`, and the new `license_files` list before hashing, as it
   already drops reference stamps. An identical re-admission of a
   version written by 0.4.0 (schema 1) is still `already admitted`
   (exit 0) under this tool, and the reverse holds for a schema-2
   version read back by this tool. `aux[].stored` stays in the
   identity: storing an input the earlier admission did not store is a
   different recipe and writes a new version.
2. **`--store-aux PATH` stores an auxiliary input.** A new repeatable
   flag. It takes the same checks as `--aux` (a regular file; base
   names unique case-insensitively across `--aux` and `--store-aux`)
   and is recorded the same way with `stored: true`. The file is
   copied into `v<N>/recipe/aux/<name>`, hashed as the staged copy is
   written, and made read-only like an output. If the staged hash
   differs from the hash taken in the checks, nothing is published and
   `admit` exits 5 naming the file ("changed during admit"). `--aux`
   keeps its meaning: hashed and recorded, not stored.
3. **License files are copied from every input.**
   - For each hub input model, every current file in its record whose
     base-name stem is `license`, `licence`, `notice`, `copying`, or
     `use_policy`, or starts with one of them followed by `-` or `_`
     (`LICENSE-MODEL`, `LICENSE_GEMMA`; review round 1 widened admit's
     rule only, pull's doc selection is unchanged) (any case, any
     extension; superseded copies skipped) is read from the archive, checked against its recorded SHA-256,
     and copied to `v<N>/recipe/licenses/<owner>--<repo>/<record path>`.
   - For each produced input version, every entry in that version's
     `license_files` is copied from that version's tree to the same
     destination path, with `via` naming the version
     (`@NS/NAME/v<N>`), so license files carry through a chain.
   - The same destination from two inputs with the same SHA-256 is
     copied once. With a different SHA-256, the second copy goes to
     `recipe/licenses/<owner>--<repo>/<sha256 first 12 hex>/<record path>`,
     so no terms are dropped.
   - A license file listed in a record but missing on disk, or not
     matching its recorded SHA-256, refuses the admission at exit 5,
     naming the file and `verify` as the next step. Nothing is copied.
   - An input model with no license file in its record is not an
     error; `admit` prints a `note:` naming it, and `licenses` still
     carries the record's license string.
4. **Recipe schema 2.** `recipe.json` gains `license_files` (each
   entry: `model_id`, `source_path`, `stored_as`, `sha256`, `size`,
   `via`) and `aux[].stored` accepts `true`. Every new admission writes
   `schema_version` 2 and `min_reader_version` 2. Existing schema-1
   recipes are never rewritten and stay readable. The list fields sort
   in the canonical form. `docs/data-structures.md`'s writer rule gains
   "a field whose files an older `verify` would report as drift raises
   `min_reader_version`".
5. **No archive marker bump.** Marker 4 stays. A 0.4.0 host reads a
   schema-2 version as needing a newer reader: `verify` and `show`
   report it as newer; `admit` and `pair add` stop at exit 1 on an
   input or paired file from it; `remove` fails closed (exit 1) while
   any schema-2 recipe is in the archive. A 0.4.0 `admit` into an id
   that holds a schema-2 version does not fail closed: it skips that
   version as newer when matching, so repeating the same admission
   writes a duplicate `v<N+1>` (exit 0). The docs say so and say to
   upgrade every host sharing an archive before the first admission
   with this tool.
6. **`verify` checks stored copies.** `recipe/aux/<name>` and
   `recipe/licenses/...` files named by the recipe are expected files,
   not drift. A stored aux file is checked like an output (size only
   under `--quick`, a streamed hash otherwise, with progress events);
   a license file is hashed every time, like a config. A missing or
   changed copy is drift (exit 5), named by its path. Any other file
   under `recipe/` that the recipe does not name stays drift, as today.
7. **`show` lists them.** Under each version, stored aux inputs print
   with `stored` and their path; hash-only ones keep `not stored`.
   License files print under the existing licenses block, each with
   its model, stored path, and `via` when carried. (`show` has no
   `--json`; that stays a TODO item.)
8. **`--plan` and `--json` say what would be copied.** `admit --plan`
   lists each aux input that would be stored and each license file
   that would be copied with its destination; the `--json` payload of
   `admit` carries the same lists. `--plan` writes nothing.
9. **`remove` sweeps them.** `remove @NS/NAME --version N` deletes the
   stored copies with the rest of the version; nothing under
   `recipe/` is reported as an unrecorded output of an unreadable
   version.
10. **A recipe input from a newer version is not fully checked.** In
    `verify`, a recipe input whose produced version needs a newer
    reader goes to the version's `unchecked` list, so the version
    reads "not fully checked" and `verify` exits 3 instead of 0. The
    `docs/cli.md` produced-verify text and the exit-3 row say so.
11. **Test fixtures keep meaning "newer".** The shared "newer recipe"
    fixture writes `RECIPE_SCHEMA_VERSION + 1`, so no test that means
    "a newer recipe" passes because schema 2 became current.
12. **Docs and version.** `docs/cli.md` (admit flags, what the recipe
    pins, layout tree, identical re-admission, `--plan`/`--json`,
    `show`, `verify`, `remove`), `docs/data-structures.md` (the `@`
    tree, `recipe.json` example and fields, writer rule, write order),
    README's `admit` paragraph, TODO, and `AGENTS.md` are updated. The
    package version goes to 0.5.0 (a format change).

13. **Details settled at plan review (2026-12-13).**
    - An identical re-admission of a schema-2 version made by this tool
      is also `already admitted`.
    - `stored_as` is relative to the version directory, always under
      `recipe/licenses/`, and validated like a record file path.
    - A carried license file (from a produced input) is checked against
      that input recipe's `license_files[].sha256`; a missing or changed
      one refuses at exit 5 with `verify --repo @NS/NAME` as next step.
    - License copies, like stored aux, are hashed from the staged copy;
      a mismatch is exit 5 "changed during admit".
    - Collision order is deterministic: candidates sort by (direct
      before carried, `model_id`, `source_path`, `sha256`); the first
      takes the plain path, the others go under `<sha12>/`.
    - One `license_files` entry per distinct (`model_id`,
      `source_path`, `stored_as`, `sha256`, `via`); each `stored_as` is
      written once.
    - `manifest-sha256.txt` stays record files only; the recipe pins
      the copies.
    - Stored-aux progress reuses the output copy/hash events with path
      `recipe/aux/<name>`.
    - `admit --json` adds `stored_aux`, `license_files` (what this run
      copied, or would copy under `--plan`; empty when already
      admitted), and `models_without_license_files`; the schema id
      stays `llm-preserver.admit/1`.
    - `--store-aux` refuses an empty or control-character base name at
      exit 2, as `--config` does.
    - A license file whose record entry has no SHA-256 is copied, the
      staged copy's hash recorded, and a `note:` says it could not be
      checked against its record.
    - `remove --version`'s plan counts stored aux and license copies
      (size from the recipe), so a large stored calibration set is not
      deleted uncounted.

## Non-goals

- **The lineage walk in `show`:** spec 0039. It is read-only and needs
  no schema change.
- **`views` for produced versions:** spec 0040.
- **An owner license for the derivative** (ADR 0006 rule 6, "the
  owner may add a license of their own"): deferred to TODO. It raises
  its own identity question (does adding one make a new version?).
- **Storing an aux input after the fact.** Versions never change; a
  re-admission with `--store-aux` writes a new version.
- **Judging license terms.** Files are copied, never read or matched
  against a use.
- **Secret-scanning aux or license files.** Aux files are opaque data
  the owner chose; license files come from the archive.
- **The reproduction check** (ADR 0006 follow-on 2) and ADR 0002's
  lineage fields (spec 0016).

## Notes

- Survey 2026-12-13 (subagent): `identity_sha256` is in
  `produced/recipe.py`; `stage.py` (252 lines) and `recipe.py` (251)
  need splits; `tests/produced_shapes.py`'s `plant_newer_recipe`
  writes schema 2 and is used by nine test files; `verify`'s expected
  set is `_unexpected` in `verify/produced_files.py`; license files
  are ordinary record entries named by stem (`selection.py`'s doc
  basenames).
- An older version cannot pin a newer one (inputs are admitted
  first), so criterion 10 protects future recipe bumps more than
  today's 0.4.0 hosts.
- A 0.4.0 host fails closed on `remove` of a model while any schema-2
  recipe is in the archive (`remove/recipe_guard` cannot read it).
  Upgrade order in the docs covers it.

## External references

None. Every value is defined by this repo's own ADRs and specs.

## Approved implementation plan

Approved 2026-12-13 by the orchestrator under the standing unattended
consent. The planner's read-back gaps are answered in criterion 13; both
`[DECISION NEEDED]` items were taken as recommended (logged below).

### Files to touch

**New src**
- `src/llm_preserver/license_stems.py` (~30): `LICENSE_STEMS`,
  `is_license_file(path)` (stem-before-first-dot rule, as
  `selection.is_doc_file`).
- `src/llm_preserver/produced/recipe_parts.py` (~150): `RecipeInput`,
  `RecipeConfig`, `RecipeAux` (`stored: bool`), `RecipeLicense` moved
  from `recipe.py`, plus new `RecipeLicenseFile` with its path
  validator; `recipe.py` re-exports.
- `src/llm_preserver/produced/stage_files.py` (~150): `_copy_and_hash`,
  `_write_recipe`, `_write_new`, `_sweep`, `_fsync_dir` moved from
  `stage.py`; adds generic `copy_hash_lock(src, target, expected_sha)`,
  stored-aux and license copy writers, and a `RecipeMaterial` dataclass
  (configs, stored aux, license copies) so `stage_version` stays at 7
  params.
- `src/llm_preserver/produced/license_copies.py` (~180): collect
  license copies (hub input: current non-superseded record entries with
  a license stem, on-disk check + hash vs record; produced input: that
  version's `license_files`), dedupe, `<sha12>` collision resolution,
  problems (exit 5, next `verify`), models without license files.
- `src/llm_preserver/verify/produced_stored.py` (~100): stored aux
  (size only under `--quick`, else streamed hash with progress
  callbacks) and license copies (always hashed); missing or changed is
  a problem naming the path.

**Edited src**
- `selection.py` (282): `_DOC_BASENAMES` built from
  `LICENSE_STEMS | {"readme"}`; must not grow.
- `produced/recipe.py` (251 → ~150): schema and min reader 2;
  `license_files` field; canonical sorts it; `identity_sha256` drops
  `schema_version`, `min_reader_version`, `licenses`, `license_files`
  by popping from the dumped dict, keeps `aux[].stored`;
  `AUX_DIRNAME`, `LICENSES_DIRNAME`, `stored_rels(recipe)`.
- `produced/stage.py` (252 → ~170): takes `RecipeMaterial`; a staged
  hash mismatch raises `AdmitRefusedError([Problem(5, ...)])` after the
  `finally` sweep.
- `produced/recipe_checks.py` (155 → ~185): `check_aux(aux, store_aux,
  findings)` checks names across both flags; `hash_aux` sets `stored`.
- `produced/request.py` (188 → ~220): `AdmitRequest.store_aux`;
  `AdmitResult.stored_aux`, `license_files`,
  `models_without_license_files` in `to_dict()`.
- `produced/admit.py` (184 → ~205): wires `store_aux`, keeps the
  `RecordBook`, calls `license_copies` before the refusal gate (so
  `--plan` refuses too), fills `license_files`.
- `produced/checked_input.py` (59 → ~70): `CheckedInput` gains
  `model_id`, `home`, `license_files` (produced inputs).
- `produced/input_checks.py`, `produced/chain_inputs.py`: fill the new
  fields.
- `cli/admit_cmd.py` (207 → ~230): `StoreAuxOption`; stderr `note:`
  per model without license files; `--plan` lines for copies.
- `cli/show_produced.py` (130 → ~150): `stored  recipe/aux/<name>`;
  a `license files:` sub-block with model, `stored_as`, `via`.
- `verify/produced_files.py`: `_unexpected` adds `stored_rels`.
- `verify/produced.py`: calls `produced_stored`; `on_model_start`
  counts stored aux; criterion 10 routes `outcome.newer` to
  `unchecked`; docstrings.
- `remove/produced.py`: plan counts stored copies.
- `pyproject.toml`, `uv.lock`: 0.5.0.
- Docs: `docs/cli.md`, `docs/data-structures.md`, `README.md`,
  `TODO.md`, `AGENTS.md`, `docs/session-notes.md`.

**Tests edited:** `tests/produced_shapes.py` (`plant_newer_recipe`
writes `RECIPE_SCHEMA_VERSION + 1` for recipe and record);
`tests/test_recipe.py` (:109 constants; :216, :227-228 to `+ 1`);
`tests/test_verify_produced.py:145` stray parametrize gains unnamed
`recipe/aux/` and `recipe/licenses/` paths. Kept:
`test_admit_recipe_inputs.py:103`, `test_cli_show_produced.py:118`.

**New test files:** `tests/license_shapes.py`,
`tests/test_recipe_schema2.py`, `tests/test_admit_identity_compat.py`,
`tests/test_admit_store_aux.py`, `tests/test_admit_license_files.py`,
`tests/test_admit_license_chain.py`,
`tests/test_verify_produced_stored.py`,
`tests/test_cli_show_produced_copies.py`; one wiring test each in
`test_cli_admit.py`, `test_admit_plan.py`, `test_cli_verify_produced.py`,
`test_cli_remove_produced.py`.

### Order of operations (gate green at each)

0. **Refactor, no behavior change:** split `recipe.py` and `stage.py`,
   extract `license_stems.py`, retarget the "newer" fixtures (pass at
   schema 1 since 2 == 1 + 1).
1. **Identity, schema 2, criterion 10:** projection first, then the
   constants and empty `license_files`; the criterion-10 verify tests.
2. **`--store-aux` end to end:** admit, verify, show, plan/json, remove.
3. **License files from hub inputs end to end.**
4. **Carry-through and collisions.**
5. **Docs, version, close-out;** grep `docs/`, `README.md`, `TODO.md`
   for `--aux`, `not stored`, `schema_version 1`, `0038`.

### Risks

- Every admission on the existing shelf now prints a "no license file"
  note and every recipe gains `license_files: []`; tests asserting
  empty stderr or exact recipe dicts break. Test-first runs the whole
  suite in passes 1 and 3 and edits what breaks.
- A schema-1 version re-admitted identically stays license-file-less
  (identity drops `license_files`); `docs/cli.md` says so.
- Stored aux is read twice (checks, then staged copy); the docs say so.
- A 0.4.0 host fails closed on `remove` once a schema-2 recipe exists;
  docs carry the upgrade order. Criterion 5 needs no code.
- License hashing is streamed, no size cap.
- Archive-planted tampering of `stored_as` is out of scope (trusted
  archive); the validator is for loud failures only.

### Out of scope

Lineage walk (0039), `views` (0040), `show --json`, an owner license,
storing aux after the fact, judging or scanning license/aux files, the
reproduction check, the archive marker, the record schema, the manifest
format, a `remove` guard on license-file sources.

## Phase handoff

**Plan approved (2026-12-13).** Read-back gaps folded into criterion 13.

**Pass 0 implemented (2026-12-13).** Refactor only: `recipe_parts.py`,
`stage_files.py`, `license_stems.py` extracted; the "newer recipe"
fixtures write `RECIPE_SCHEMA_VERSION + 1`. Gate green, 4085 passed.

**Pass 1 test-first (2026-12-13).** New `test_recipe_schema2.py`,
`test_admit_identity_compat.py`, `test_verify_produced_stored.py`
(criterion 10 only); edited `test_cli_verify_produced.py` and
`test_recipe.py:109` (now the constants). 23 reds, each for the
missing feature (constants, identity, `RecipeLicenseFile` import,
`stored` literal, exit 0 vs 3). Scope audit: only `tests/` changed.
Rejected-value search: `recipe_schema_version`, `min_reader_version`,
`"schema_version": 1`, `schema_version=1`, whole-recipe dict compares;
the only "current = 1" pin was `test_recipe.py:109`. A simulated
schema-2 run broke no existing test. Pin kept: the 0.4.0 identity
compat test passes today and goes red if the constants move before the
projection.

**Pass 1 implemented (2026-12-13).** Schema 2/2, `RecipeLicenseFile`
(path rule reuses `FileEntry`'s), identity pops the format fields,
criterion 10 routed to `unchecked`. Gate green, 4109 passed.

**Pass 2 test-first (2026-12-13).** New `stored_aux_shapes.py`,
`test_admit_store_aux.py`, `test_admit_store_aux_checks.py`,
`test_cli_show_produced_copies.py`; aux tests appended to
`test_verify_produced_stored.py`; one wiring test each in
`test_cli_admit.py`, `test_admit_plan.py`, `test_cli_remove_produced.py`;
two stray cases in `test_verify_produced.py` (pins: unnamed and
hash-only files under `recipe/aux/` stay drift). 28 reds, each for the
missing feature (`AdmitRequest.store_aux`, no such option, stored copy
read as unrecorded, show/remove without the copy). Scope audit: only
`tests/` changed. Rejected-value search: `not stored`, `stored: false`,
`recipe/aux`; kept hash-only pins at `test_admit_recipe_inputs.py:103`,
`test_cli_show_produced.py:118`, `test_cli_admit.py:177` (`--aux`
keeps its meaning).

**Pass 2 implemented (2026-12-13).** `--store-aux`, `RecipeMaterial`,
`copy_hash_lock`/`store_copies`, `verify/produced_stored.py`, show and
remove plan. Gate green, 4140 passed.

**Passes 3 and 4 test-first, combined (2026-12-13).** They share one
module (`license_copies.py`), so one round. New `license_shapes.py`,
`test_admit_license_files.py`, `test_admit_license_chain.py`; license
cases appended to `test_verify_produced_stored.py` and
`test_cli_show_produced_copies.py`; wiring in `test_admit_plan.py`,
`test_cli_admit.py`, `test_cli_remove_produced.py`; one stray case in
`test_verify_produced.py`. 26 reds, each for the missing feature. Scope
audit: only `tests/` changed. A simulated "no license file" note broke
no existing test. Rejected-value search: `recipe/licenses`,
`license_files`, `models_without`, empty-stderr asserts; kept
`test_admit_identity_compat.py:87` (already-admitted looks at outputs
only).

**Passes 3 and 4 implemented (2026-12-13).** New
`produced/license_copies.py`, `produced/license_paths.py`; admit,
stage, verify, show, CLI notes. Gate green, 4170 passed.

**Docs pass (2026-12-13).** cli.md, data-structures.md, README, TODO
(next spec 0039; views now 0040; owner-license item), AGENTS.md,
product roadmap; version 0.5.0. The views skip reason moved from 0039
to 0040 test-first. Gate green, 4170 passed.

**Review round 1 (2026-12-13).** Reviewer and adversarial reviewer in
parallel. Fixed test-first: a stored aux or license file that changes
size while hashed was published with a wrong size (both reviewers,
reproduced) — `steady_hash` re-stats, `store_copies` checks size too;
notes claimed copies on already-admitted and `--plan` runs; the
`LICENSE-MODEL` name gap (decision below); `remove` of an unreadable
version now counts `recipe/aux/` and `recipe/licenses/` from disk
(decision below); one definition of stored-copy paths
(`produced/stored_copies.py`); two tautological tests deleted. Docs:
a 0.4.0 `admit` into an id holding a schema-2 version writes a
duplicate `v<N+1>` (reproduced against main's code); criterion 5
corrected. TODO gained three items. Gate green, 4185 passed.

**Review round 2 (2026-12-13).** Fresh adversarial review: round-1
fixes hold, no regressions; 0.4.0 behavior checked against main's code
matches the corrected docs. Fixed: license-copy doc examples now use
pull's real `<format>/docs/<ns>--<repo>/` record paths; the remove
read-path exception in data-structures; the exit-5 row covers a size
change while hashed; exact `stored_aux`/`license_files`/
`models_without_license_files` payload pins; `(recipe copy)` pinned on
readable previews; a source that vanishes after the checks now names
the file at exit 3 (test-first); one TODO line for `LICENSES/` folders.
Gate green, 4186 passed.

## Standing decisions

- Unattended run authorized by Brian (2026-12-13): "yes, draft spec
  0038, run unattended". As for specs 0036 and 0037: the orchestrator
  approves the spec and the plan on its recommendations, resolves
  `[ask-user]` and `[DECISION NEEDED]` items the same way, and logs
  each under `## Unattended decisions`. It stops for commit approval
  and for any question only the owner can answer. The > 5 files rule
  is covered by this consent. No commits, pushes, or PRs without
  Brian's approval.

## Unattended decisions

- **Q:** Scope of spec 0038. **Chose:** stored aux, license files, the
  identity fix, and the newer-input hardening item; the lineage walk
  to 0039 and `views` to 0040. **Alternatives:** all three ADR 0006
  items in one spec (the TODO entry's plan). **Why:** the survey found
  the schema bump is a cross-host compatibility change with its own
  identity risk and two file splits; the walk is read-only and
  independent, and a separate review keeps this one focused.
  **Files:** this spec, TODO, `AGENTS.md`. **Reverse:** fold 0039 back
  in. — kept
- **Q:** Flag shape for storing an aux input. **Chose:** a separate
  repeatable `--store-aux PATH`; `--aux` keeps "hash only".
  **Alternatives:** a `PATH:store` suffix on `--aux`; a global
  `--store-all-aux`. **Why:** ADR 0006 rule 3 makes storage a choice
  per input; a separate flag is plain for an agent and keeps every
  existing `--aux` call's meaning. **Files:** `cli/admit_cmd.py`,
  `produced/request.py`. **Reverse:** rename the flag before release. — kept
- **Q:** Where stored copies live. **Chose:** `v<N>/recipe/aux/` and
  `v<N>/recipe/licenses/`, next to `recipe/configs/`. **Alternatives:**
  top-level `v<N>/aux/` and `v<N>/licenses/`. **Why:** the top level
  of a version holds format directories (outputs); `remove` and
  `verify` already treat `recipe/` as recipe material, not outputs.
  **Files:** `produced/stage*.py`, `verify/produced_files.py`.
  **Reverse:** move the paths before any schema-2 version exists. — kept
- **Q:** Does `aux[].stored` count toward the identity? **Chose:**
  yes; storing an input the earlier admission did not store writes a
  new version. **Alternatives:** ignore it, so the re-admission is a
  no-op and the copy is never stored. **Why:** a version never
  changes, so a no-op would make storing impossible after the fact;
  the cost is a duplicate of the outputs, which the owner chose.
  **Files:** `produced/recipe*.py`. **Reverse:** add `stored` to the
  identity projection's dropped fields. — kept
- **Q:** Which license files are copied from a hub input. **Chose:**
  every current record file with a license stem (`license`, `licence`,
  `notice`, `copying`, `use_policy`), from every artifact of that
  model, at its record path. **Alternatives:** only the artifact that
  holds the input file; only one file per model. **Why:** license files
  are small and the terms are the point; copying them all at their
  record paths is lossless and needs no picking rule (ADR 0006 rule 6:
  carried, never judged). **Files:** new license-copy module.
  **Reverse:** filter by the input file's top-level directory. — kept
- **Q:** Two inputs carry the same license path with different
  contents. **Chose:** keep both; the second goes under a
  `<sha256 first 12 hex>/` subdirectory. **Alternatives:** refuse the
  admission; keep only the first. **Why:** refusing blocks an
  admission over a rare re-pull; dropping one loses terms. **Files:**
  new license-copy module. **Reverse:** refuse at exit 5 instead. — kept
- **Q:** How an older tool meets a schema-2 recipe. **Chose:** always
  write `min_reader_version` 2 on new admissions. **Alternatives:**
  `min_reader_version` 1 (a 0.4.0 `verify` would call every stored
  copy drift, exit 5); write schema 1 when nothing is stored or copied
  (almost every hub input has a license file, so it gains little).
  **Why:** an older tool should say "upgrade", not "damaged".
  **Files:** `produced/recipe*.py`, `docs/data-structures.md`.
  **Reverse:** none needed before release. — kept
- **Q:** An owner license for the derivative (ADR 0006 rule 6).
  **Chose:** defer to TODO. **Alternatives:** a `--license FILE` flag
  now. **Why:** it raises its own identity question and no admission
  has needed it yet. **Files:** TODO. **Reverse:** add the flag in a
  later spec. — kept
- **Q:** A license file whose record entry has no SHA-256. **Chose:**
  copy it, record the staged copy's hash, print a `note:`.
  **Alternatives:** refuse; skip it. **Why:** refusing blocks an
  admission over metadata, skipping drops terms. **Files:**
  `produced/license_copies.py`. **Reverse:** refuse at exit 5. — kept
- **Q:** Does `remove --version`'s plan count stored copies? **Chose:**
  yes, size from the recipe. **Alternatives:** count record outputs
  only, as today. **Why:** a large stored calibration set should not
  be deleted uncounted. **Files:** `remove/produced.py`. **Reverse:**
  drop the added entries. — kept
- **Q:** A produced input whose recipe lists no license files (a
  schema-1 version). **Chose:** name it in
  `models_without_license_files` with the same `note:`.
  **Alternatives:** name hub models only. **Why:** the note tells the
  owner the derivative carries no license file from that input, which
  is true either way. **Files:** `produced/license_copies.py`.
  **Reverse:** skip produced inputs there (one line). — kept
- **Q:** A sha12 directory that itself collides. **Chose:** fall back
  to the full SHA-256 as the directory name. **Alternatives:** refuse.
  **Why:** lossless and deterministic; practically unreachable.
  **Files:** `produced/license_paths.py`. **Reverse:** refuse at exit 5. — kept
- **Q:** A damaged license file on an input during an otherwise
  identical re-admission. **Chose:** refuse at exit 5, since input
  checks run before the already-admitted test (as spec 0036 does for
  input files). **Alternatives:** skip license checks when already
  admitted. **Why:** one order of checks; the owner learns of damage
  either way. **Files:** `produced/admit.py`. **Reverse:** move the
  license collection after the match. — kept
- **Q:** License names like `LICENSE-MODEL` (review round 1,
  `[ask-user]`). **Chose:** widen admit's rule only: a stem, or a stem
  followed by `-` or `_`; pull's doc selection unchanged, its gap to
  TODO. **Alternatives:** widen the shared rule (changes what `pull`
  fetches); accept the gap and reword the note. **Why:** copying an
  extra small file costs nothing, missing terms defeats criterion 3;
  pull's selection is outside this spec. Side effect: a code file such
  as `license_check.py` is now copied too. **Files:**
  `license_stems.py`. **Reverse:** restore the exact-stem rule. — kept
- **Q:** `remove --version` on a version whose recipe it cannot read
  (review round 1, `[ask-user]`). **Chose:** count files under
  `recipe/aux/` and `recipe/licenses/` from disk, labelled
  `(recipe copy)`; readable versions get the same label. **Alternatives:**
  keep criterion 9's "not reported" and add a docs caveat. **Why:**
  criterion 13 says a large stored set is never deleted uncounted.
  **Files:** `remove/produced.py`, `cli/remove_produced.py`.
  **Reverse:** drop the disk listing. — kept
- **Q:** Criterion 5 said a 0.4.0 `admit` fails closed. **Chose:**
  correct the spec and docs: a 0.4.0 `admit` into the same id writes a
  duplicate version (exit 0); `admit`/`pair add` with an input from a
  schema-2 version stop at exit 1. **Alternatives:** a marker bump to
  lock 0.4.0 out (locks it out of the whole archive). **Why:** same
  reasoning as spec 0037's decision: the owner's three hosts are the
  only installs and upgrade together. **Files:** spec, docs.
  **Reverse:** bump the marker. — kept
