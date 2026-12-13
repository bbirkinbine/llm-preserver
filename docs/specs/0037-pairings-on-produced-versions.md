# 0037 — Pairings and Pair Test on Produced Versions

**Status:** shipped (PR #99)
**Last updated:** 2026-12-12
**Depends on:** 0033, 0035, 0036

## Goal

Let a pairing name the files of a produced version (spec 0036's
`@NAMESPACE/NAME/v<N>`) the way it names a hub model's files, so a
model the owner made can be recorded with the engine commit that ran
it and then proven runnable offline with `pair test`. This is the
headline consequence of [ADR 0006](../adr/0006-produced-artifacts.md)
(rule 1: "Pairings (ADR 0004) reference produced artifacts by the same
id"; rule 10: a reference to a produced artifact pins both the file and
the version, kind `produced`), and the first of the three specs that
finish ADR 0006 follow-on 1 after spec 0036. Commands keep the
agent-first contract of [ADR 0005](../adr/0005-agent-first-command-contract.md)
and every new link is pinned (ADR 0004 rule 12).

Why now: the archive holds its first produced version, and `pair add`
refuses it. Until a produced model can be paired and tested, the
archive keeps the bytes of the owner's own models but not the proof
that they run.

## Success criteria

1. **`pair add` accepts a produced model id.** `MODEL_ID` may be
   `@NAMESPACE/NAME`, an admitted id in the archive's exact spelling (a
   case variant is refused, naming the archived spelling, as for hub
   ids). The pairing is filed under
   `pairings/@NAMESPACE/NAME/<YYYY-MM-DD>-<engine>[-N]/`, the same
   two-level shape as `pairings/<owner>/<repo>/`; the version is not a
   directory level. Every other `pair add` rule is unchanged.
2. **`--file` names a produced file.** Within a produced `MODEL_ID`,
   `PATH` is `v<N>/<format>/<file>` (the version, then the path `show`
   lists under it). A file of another model is named in full: a hub
   file as today (`OWNER/REPO/PATH`), a produced file as
   `@NAMESPACE/NAME/v<N>/PATH`. A hub `MODEL_ID` may pair a produced
   companion and the reverse. The primary must belong to `MODEL_ID`.
   One pairing may hold files of two versions of the same id; the same
   file named twice is refused by its full target.
3. **Produced files are checked like hub files, all at once.** The
   version must exist with a readable record and a readable recipe;
   the file must be in the version's record with a SHA-256, and on disk
   as a regular file whose size matches. Each problem names the
   argument it concerns; the refusal lists every problem, and nothing
   is written. Exit codes follow the hub rule: a missing or wrong input
   (unknown version, file not in the record, no SHA-256) is 2; a file
   that drifted on disk (size mismatch, not a regular file) or a recipe
   that no longer hashes to its record's pin is 5; a version whose
   record or recipe needs a newer reader is 1.
4. **Two pins per produced file.** `pairing.json` stores a produced
   file as its `model-file` reference (target
   `@NAMESPACE/NAME/v<N>/PATH`, pinned by the file's SHA-256) plus a
   `version` reference of kind `produced` (target
   `@NAMESPACE/NAME/v<N>`, pinned by the version's recipe SHA-256). A
   hub file has no `version` field. Identical re-runs of `pair add`
   stay no-ops, and the version pin is part of a pairing's identity.
5. **`pairing.json` schema 2, only when needed.** A pairing with at
   least one produced file is written with `schema_version` 2 and
   `min_reader_version` 2. A pairing of hub files only is still written
   as schema 1, byte-for-byte as today, so older tools keep reading it.
   A schema-1 reader meeting a schema-2 file reports it as newer (the
   spec 0034 rule), never as corrupt.
6. **`pair test` runs a produced pairing.** The qualified id is
   `@NAMESPACE/NAME/PAIRING_ID`. The primary's path resolves inside
   the version directory; the sandbox, match rule, and result files are
   unchanged. A pass makes the pairing `proven`. A produced file that
   changed since the pairing (its file or recipe pin no longer
   matches, or the version is gone) refuses at 5 naming the target, as
   a changed hub file does; a version that needs a newer reader exits 1.
7. **`pair list` shows produced pairings.** With no filter it lists
   them with the hub ones; `pair list @NAMESPACE/NAME` lists the
   pairings filed under that id (as the hub filter does; companion uses
   are not listed).
   `--json` carries the same fields as for hub pairings, with each
   produced file's version pin.
8. **`status` and `show` show the state.** A produced row's pairing
   cell in `status` shows the same `recorded` / `proven` mark as hub
   rows (today it prints `-`). The cell is per version row and counts
   the pairings that use any file of that version: the bare pairing id
   when it is filed under that produced id, the qualified id otherwise;
   an unreadable pairing filed under the id shows `unknown` or `newer
   pairing`, as for hub rows. `show @NAMESPACE/NAME` lists, under each
   version, the pairings that use its files, with their state; hub
   `show` lists a pairing that uses a produced companion as it lists
   any pairing.
9. **`verify` checks produced references.** For each pairing, each
   produced file's version must exist, its recipe must still hash to
   the pinned SHA-256, and the file must be in that version's record
   with the pinned SHA-256. A mismatch or missing target is reported
   as a pairing problem, as broken hub references are today.
10. **`remove` keeps pairings whole.** `remove @NAMESPACE/NAME
    --version N` refuses (exit 2) while any pairing uses a file of
    version N, naming each pairing, exactly as `remove` refuses a hub
    file a pairing uses. The tool still never deletes anything under
    `pairings/`.
11. **`--plan` and `--json` unchanged in shape.** `pair add --plan`
    reports the pairing that would be written, including version pins,
    and writes nothing. Exit codes keep their meaning.
12. **Docs.** `docs/cli.md` (`pair add`, `pair list`, `pair test`,
    `status`, `show`, `verify`, `remove`, "Where a pairing lives"),
    `docs/data-structures.md` (pairing schema 2 and the `version`
    field), README where it describes pairings, TODO (specs 0038 and
    0039 queued), and the stale roadmap in
    `docs/specs/0000-product.md` (pairings and the load test shipped;
    produced artifacts first half shipped as 0036). The `views` skip
    reason for `@` ids names spec 0039 instead of 0037.
13. **Upgrade before the first produced pairing.** A tool at 0.3.0 or
    earlier reads a schema-2 `pairing.json` as newer, so its `verify`
    exits 1 and its hub `remove` fails closed; but a 0.3.0
    `remove @NAMESPACE/NAME --version N` does not read `pairings/` and
    would delete a paired version (review round 1). `docs/cli.md` says that every
    host sharing an archive upgrades before the first produced pairing
    is recorded. The package version goes to 0.4.0 (the `pairing.json`
    format changes); tagging stays the owner's.

## Non-goals

- **Storing auxiliary inputs, copying input license files, and the
  lineage walk in `show`:** spec 0038. They share one `recipe.json`
  schema bump, and that bump must first take `schema_version` /
  `min_reader_version` out of the recipe identity projection, or an
  identical re-admission after the upgrade would duplicate a version
  (0036 criterion 13).
- **`views` for produced versions:** spec 0039, or later when a
  runtime needs it.
- **An archive marker bump.** Marker 4 already covers `@` directories,
  and `pairings/@NAMESPACE/NAME/` walks as two levels in marker-4
  tools; the per-file `pairing.json` schema carries the change.
- **Engine binaries or images** (ADR 0004 boundary), and `--patch` /
  `--copy` (cut from spec 0033).
- **Changing hub-only pairings.** Their bytes, schema, and behavior
  stay as they are.

## Notes

- The resolver for `@NAMESPACE/NAME/v<N>/PATH` already exists in
  `produced/chain_inputs.py` (`check_produced_input`), but `produced/`
  imports from `pairings/`, so reusing it from `pairings/` risks a
  circular import; the plan decides where a shared resolver lives.
- Hub-only parsers to widen: `pairings/index.py` (`file_keys`, which
  feeds the remove guards), `verify/pairings.py`, `cli/show_cmd.py`,
  `loadtest/paired_files.py`, `loadtest/checks.py`; and
  `paths.model_pairings_dir`, which refuses `@` today.
- Live check after merge: the admitted
  `@bbirkinbine/gemma-4-31B-it-MTP-GGUF` v1 is an MTP head, not a
  model that runs on its own. The live check either pairs it as the
  `draft` companion of its hub base, or admits a small runnable quant
  and pairs that as a produced primary; the plan proposes which.

## External references

None. No value in this spec depends on an outside authority.

## Approved implementation plan

Approved by the orchestrator under the unattended consent in
`## Standing decisions` (2026-12-12), with D1-D4 resolved as
recommended (see `## Unattended decisions`). The planner's text follows
verbatim, minus its spec read-back (folded into the criteria above).

### Files to touch

Source (about 24 files; the unattended consent covers the > 5 files rule):

- `src/llm_preserver/pairings/file_entries.py` (new, leaf): `find_file_entry` (moved from `inputs.py`) and `check_entry_on_disk` (moved from `checks.py`), both re-exported from their old homes so no other importer changes. Breaks the import cycle (D1).
- `src/llm_preserver/produced/chain_inputs.py`: import from `pairings.file_entries`. No behavior change.
- `src/llm_preserver/pairings/models.py`: `PairedFile.version: Reference | None` replaces the `@` refusal (an `@` target requires a `produced` version whose target is the file's home; a hub target forbids it); `version` excluded from the dump when None so hub output, including `pair add/list --json`, stays byte-identical; `PAIRING_SCHEMA_VERSION = 2`; a schema-1 file holding a produced file is invalid; `to_json_text` adds `min_reader_version: 2` when schema is 2; `content_key` includes `(version.target, version.pin)`. About 230 lines.
- `src/llm_preserver/pairings/paths.py`: `model_pairings_dir` accepts `@NS/NAME` via `ProducedId.parse` (`produced.ids` imports no pairings module).
- `src/llm_preserver/pairings/produced_files.py` (new): produced `MODEL_ID` check (admitted, exact spelling), resolves `v<N>/PATH` and `@.../v<N>/PATH` through `check_produced_input` into a `ResolvedFile` with `version`; `archived_file_path(root, target)` for hub and produced forms.
- `src/llm_preserver/pairings/inputs.py`: `ResolvedFile.version` field. `inputs.py` must not import `produced.*`.
- `src/llm_preserver/pairings/checks.py`: `check_files` dispatches hub vs produced, keeps the ambiguity rule (inside a produced id, `v1/x/y` could also read as hub repo `v1/x`), skips `check_on_disk` for produced files (already checked by `check_produced_input`).
- `src/llm_preserver/pairings/add.py`: schema 1 or 2 by content; `_paired` carries `version`.
- `src/llm_preserver/pairings/render_md.py`: PAIRING.md prints the version pin line.
- `src/llm_preserver/pairings/index.py`: `file_keys` switches to `parse_file_target` (today it would raise on `@` targets and crash `status`/`remove`); adds `referencing_version(produced_id, N)`. Watch size: 257 now, about 270 after.
- `src/llm_preserver/verify/produced_refs.py` (new): the produced branch of `verify/produced.py::_check_input`, shared by recipes and pairings.
- `src/llm_preserver/verify/produced.py`: uses it (shrinks).
- `src/llm_preserver/verify/pairings.py`: a produced-file branch in `_check` (today `file_problem` crashes on `@`). About 260 lines after.
- `src/llm_preserver/loadtest/checks.py`: accepts the `@NS/NAME/ID` qualified id; primary via `archived_file_path`; updates `_ID_FORM`.
- `src/llm_preserver/loadtest/paired_files.py`: produced branch via `check_produced_input`; its problems become code 5 plus `CHANGED`; a file or version pin mismatch is 5; a newer version exits 1.
- `src/llm_preserver/remove/pairing_guard.py`: new `refuse_paired_version(root, id, N)`: exit 2 naming each pairing; fails closed (exit 1) on unreadable or newer pairings.
- `src/llm_preserver/remove/produced.py`: calls it after `refuse_pinned_version`.
- `src/llm_preserver/cli/status_sources.py`: `pairing_cell` gains a version-scoped form (files of `@NS/NAME/vN`, filed under `@NS/NAME`). About 255 lines.
- `src/llm_preserver/cli/archive_cmds.py`: produced rows use that cell instead of `-`; take `(id, N)` from `iter_produced_versions`, never parse the label.
- `src/llm_preserver/cli/show_pairings.py` (new): `_pairing_lines` and the echo move out of `show_cmd.py` and widen to `parse_file_target` (today hub `show` raises on a produced companion; `show_produced` cannot import `show_cmd`, which imports it).
- `src/llm_preserver/cli/show_cmd.py`: uses it.
- `src/llm_preserver/cli/show_produced.py`: pairings under each version, plus unread pairings filed under the id.
- `src/llm_preserver/cli/pair_cmd/add.py`, `list_cmd.py`, `loadtest.py`: help text only (`@NS/NAME`, `v<N>/PATH`).
- `src/llm_preserver/views/sources.py`: skip reason 0037 -> 0039 (D4).
- `pyproject.toml` (`[project] version` only, never `[tool.uv]`) and `uv.lock`: 0.4.0, since the `pairing.json` format changes (0036 precedent; tagging needs Brian).

Existing tests superseded or broken (test-first edits them; none deleted):

- `tests/test_pairings_model.py::test_a_paired_file_of_a_produced_version_is_refused_until_spec_0037`: retarget to "an `@` file needs a matching produced version pin; a hub file has none".
- `tests/test_cli_pair.py::test_pair_add_refuses_a_file_of_a_produced_version_at_exit_two`: retarget into the `pair add` wiring test (exit 0, `version` in `--json`).
- Fixtures using "schema 2 = newer" move to schema 3: `tests/pairing_shapes.py::newer_readable_pairing`; `tests/test_pairings_model.py` lines 168, 170 and the parameters at 233; `tests/test_cli_pairing_proven.py:233`; `tests/test_cli_verify_pairings.py:106`; `tests/test_pairings_index.py:169`; `tests/test_remove_pairings.py:131`; `tests/test_verify_pairings.py:104`. `tests/test_pairings_result_history.py` is a different file schema; leave it.
- `tests/test_views_sources.py::test_a_produced_id_is_skipped_whole_with_a_reason_naming_spec_0037`: name 0039.
- `tests/test_verify_produced.py` already covers the extracted produced-ref check; no duplicate.

Docs: `docs/cli.md` (`pair add`, `pair list`, `pair test`, "Where a pairing lives", `status`, `show`, `verify`, `remove`; stale "spec 0037's" lines at 2071 and 2980 become shipped, 2684 and 3870 become 0038 and 0039; the upgrade-every-host note); `docs/data-structures.md` (pairing schema 2, `version`; line 737 "0037's" -> 0038); `README.md`; `docs/specs/0000-product.md` roadmap lines 200-204; `TODO.md` ("Next spec (0037)" -> 0038/0039 queued, `## Shipped` entry); `AGENTS.md` current state; `docs/session-notes.md`; spec status and dashboard.

### Order of operations

Each pass: test-first, then implement. One branch, `spec-0037-pairings-on-produced-versions`.

1. **`pair add` and `pair list` end to end.**
   - Tests: `test_pairings_model.py` (version validator rules; a hub-only `to_json_text` matches a pinned schema-1 golden exactly, no `version` key; schema 2 carries `min_reader_version: 2`; with `PAIRING_SCHEMA_VERSION` monkeypatched to 1 a written schema-2 file raises `PairingNewerError`; `content_key` differs when only the version pin differs; the schema-3 fixture retargets). New `tests/test_pairings_produced.py` at the `add_pairing` level (produced primary as `v1/PATH` filed at `pairings/@NS/NAME/<date>-<engine>/`; hub `MODEL_ID` with an `@` companion; produced `MODEL_ID` with a hub companion; both pins stored; identical re-run no-op; case-variant id refused naming the archived spelling; unknown version, file not in record, no SHA refuse at 2; size drift and an altered recipe refuse at 5; all problems in one refusal, nothing written; newer version record or recipe exits 1; a primary from another model refused; `--plan` writes nothing and shows the version pin; `model_pairings_dir("@ns/x")` works and a malformed `@` id raises `ValueError`). `test_pairings_index.py`: `file_keys` and `referencing_version` for produced targets. Wiring: the retargeted `test_cli_pair.py` test; one `pair list @NS/NAME --json` test.
   - Implement: `file_entries.py`; `chain_inputs` import; `models`, `paths`, `produced_files`, `inputs`, `checks`, `add`, `render_md`; `index.file_keys` (must land here or `status`/`remove` crash on the first produced pairing); CLI help.
2. **Readers.**
   - Tests: `test_verify_pairings.py` (intact; recipe altered; file SHA mismatch; version dir gone; newer version is a "not checked" note) plus a CLI wiring test in `test_cli_verify_pairings.py` exiting 5. `test_cli_status_produced.py` (version row `<id> recorded`, then `proven` after a passing result; unreadable pairing filed under the id shows `unknown`; hub row paired through a produced companion shows the qualified `@.../<id>`). `test_cli_show_produced.py` (pairings per version, with state). `test_cli_show_pairings.py` (hub `show` lists a pairing with a produced companion).
   - Implement: `verify/produced_refs.py`, `verify/pairings.py`, `status_sources`, `archive_cmds`, `show_pairings.py`, `show_cmd`, `show_produced`.
3. **`pair test`.**
   - Tests in `test_loadtest_archive_checks.py` (`@NS/NAME/ID` resolves; `LLM_PRESERVER_PRIMARY` inside `v<N>/`; changed produced file, recipe, or removed version gives 5 naming the target; newer version exits 1). Wiring: one `pair test @NS/NAME/ID` CLI run in `test_cli_pair_test.py` with `loadtest_shapes`, then `pair list` shows `proven`.
   - Implement: `loadtest/checks.py`, `loadtest/paired_files.py`.
4. **`remove`.**
   - Tests in `test_remove_pairings.py` via `plan_version_removal` (vN refused while a pairing uses its file, as primary under `@` and as companion under a hub model; another version still removable; an unreadable pairing fails closed at 1). Wiring: one test in `test_cli_remove_produced.py` (exit 2, nothing deleted).
   - Implement: `pairing_guard.refuse_paired_version`, call from `remove/produced.py`.
5. **Docs sweep, D4, version bump, close-out.** Grep `docs/`, `README.md`, `TODO.md` for `0037`, `produced versions are not`, `OWNER/REPO/PAIRING_ID`, and `"-"` pairing-cell prose. Then `/review-check` including `.agentic/hooks/closeout-check.sh` and `uv run mypy --platform linux src/`.

### Risks

- D1-D4: resolved as recommended (`## Unattended decisions`).
- Upgrade ordering: the first produced pairing makes `verify` exit 1 and `remove` fail closed on hosts at 0.3.0 or earlier. Upgrade every host sharing the archive before the live check; say so in `docs/cli.md` and the session note. *(Corrected in review round 1: a 0.3.0 `remove --version` does not read `pairings/` and would delete a paired version; see criterion 13 and the last unattended decision.)*
- Byte-for-byte schema 1: emitting `"version": null` breaks criterion 5; the pass-1 golden test guards it. `launch`/`note` still dump `null`, so no global `exclude_none`.
- 300-line limit: watch `index.py`, `verify/pairings.py`, `status_sources.py`, `loadtest/checks.py`.
- About 24 source files against the survey's 14: the cycle fix, extracting rather than duplicating verify/show helpers, and help text. No behavior beyond the spec plus D4.
- Live check after merge: admit a small runnable quant and pair it as a produced primary (`pair add @bbirkinbine/<name> --file v1/<gguf>:primary ...`, `pair test @bbirkinbine/<name>/<id>` on a Linux host with `bwrap`), then `status`, `show`, `verify`, and `remove --version 1` refused. Optionally also record the MTP head as the `draft` companion of its hub base; that pass does not prove the draft loads unless the script makes the engine load it.

### Out of scope

Aux storage, license copies, lineage walk, recipe schema bump (0038); views (0039); archive marker bump; `--patch` / `--copy`; engine binaries; hub-only pairing changes; pairing retirement or `remove` touching `pairings/`; the `admit` hub-input path keeps its imports through the re-exports.

## Phase handoff

**Plan approved (2026-12-12).** Spec criteria amended from the
planner's read-back gaps (1, 2, 3, 6, 7, 8, 12, new 13). Next: pass 1
test-first.

**Pass 1 test-first (2026-12-12).** New: `test_pairings_model_produced.py`,
`test_pairings_produced.py`, `test_pairings_produced_checks.py`,
`test_cli_pair_produced.py`; two produced tests in
`test_pairings_index.py`. Split from the plan's file names to stay under
300 lines. Orchestrator re-ran: 40 red (today's `@` refusal,
`version` extra-forbidden, `model_pairings_dir` refusing `@`, exit-code
asserts), 1 golden pin green; scope audit clean (tests only); 128
current-behavior tests green. "Newer pairing" fixtures moved from schema
2 to 3. Rejected-value search: `0037`, `produced versions are not`,
`hub model's file`, `must be a hub`, `model_pairings_dir`; one kept
match, the `views` skip test, moved in pass 5 (D4).

**Pass 1 implemented (2026-12-12).** All 53 pairing tests green;
ruff, mypy (also linux) clean; implementer's full suite 4008 passed,
15 skipped. Deviations accepted: `resolve_produced` re-reads the
version record for the file entry (no change to
`produced/checked_input.py`); `inputs._lookup` / `_companion` made
public for reuse; schema constants and `written_schema_version()`
named in `models.py`.

**Pass 2 test-first (2026-12-12).** New `test_verify_pairings_produced.py`;
extended `test_cli_verify_pairings.py`, `test_cli_status_produced.py`,
`test_cli_show_produced.py`, `test_cli_show_pairings.py`;
`produced_shapes.rewrite_recipe` helper. Orchestrator re-ran: 21 red
(8 `ValueError` from the hub-only `split_model_file_target` inside
`verify/pairings.py`, the parser this pass widens, accepted as the
missing behavior; 13 behavior asserts), scope audit clean. Kept
matches: `test_split_model_file_target_stays_hub_only` (the function
stays hub-only), the `views` skip test (pass 5).

**Pass 2 implemented (2026-12-12).** One test was wrong, not the code:
the `newer` case of the unread-pairing status test kept the produced
pairing's `min_reader_version: 2`, which spec 0034's rule reads as
readable. The orchestrator set `min_reader_version: 99` in the fixture.
Then all 55 pass-2 tests green; ruff, mypy (also linux) clean.
Deviations accepted: `produced/walk.py` (`produced_summaries` returns
`(ProducedId, N, summary)` so `archive_cmds` never parses the label);
`PairingIndex.latest_proven` replaced by `index.newest()` to keep
`index.py` under budget; pin compare lowercases (pins are lowercase).

**Pass 3 test-first and implementation (2026-12-12).** New
`test_loadtest_produced.py`, `loadtest_shapes.produced_pair_shelf`, one
CLI wiring test in `test_cli_pair_test.py`. Orchestrator re-ran: 12 red
(the hub-only parser in `loadtest/` refusing `@` targets at 2), scope
clean. Implemented in `loadtest/checks.py` and `loadtest/paired_files.py`
reusing `verify/produced_refs.check_produced_ref`; every produced
problem is code 5 with the CHANGED remedy (a gone version included,
D3); a version needing a newer reader exits 1. 80 loadtest and pair
test tests green, ruff and mypy (linux) clean on `src/`. Known
coupling: `paired_files` treats any note from `check_produced_ref` as
the newer-reader case (the only note it emits today) and strips its
`named: ` prefix; the exit-1 message drops the schema number.

**Pass 4 test-first (2026-12-12).** New `test_remove_pairings_produced.py`,
one wiring test in `test_cli_remove_produced.py`. Orchestrator re-ran: 4
red (DID NOT RAISE; CLI exit 0 deleting the version), 2
current-behavior pins green; scope clean (only pass 3's `loadtest/`
outside `tests/`). Rejected-value search: no test removes a paired
version.

**Pass 4 implemented (2026-12-12).** `remove/pairing_guard.refuse_paired_version`
(new `PairedVersionError`, a `RemoveUserError`, exit 2, naming each
pairing as `<home> <id>`; fails closed at 1 on unreadable or newer
pairings, as the hub guard does), called from `plan_version_removal`
after the recipe guard. Deviation accepted: a new error class instead
of `PairedFilesError`, whose advice ("remove only files no pairing
names") does not fit a whole-version removal. 55 remove tests green.

**Docs sweep and review round 1 (2026-12-12).** Docs pass (cli.md,
data-structures.md, README, 0000 roadmap, TODO 0038/0039, D4, version
0.4.0) then gate green (4048 passed, 15 skipped). Reviewer and
reviewer-adversarial in parallel. Adversarial `[ask-user]`, reproduced:
a 0.3.0 `remove --version` deletes a paired version; resolved by
correcting criterion 13 and the docs, no marker bump (see the last
unattended decision). Auto-fixes, test-first: `pair add --plan` text
shows one `version:` line per distinct version (red: 0 == 1);
`RefOutcome.newer` replaces "any note means newer" in `pair test`
(red: AttributeError); `PairingIndex.latest` deleted (no caller);
AGENTS.md next spec 0038; new tests of existing behavior all green
first run (ambiguity rule, bare-path hint, drifted own reading, hub
remove of a produced pairing's companion, PAIRING.md versions section,
`verify --repo @id` scoping); a `verify` docs sentence contradicting
the code fixed. Gate after the round: 4062 passed, 15 skipped; ruff,
mypy (also linux) clean.

**Review round 2 (2026-12-12).** Fresh adversarial review confirmed the
round-1 fixes against the real 0.3.0 code (criterion 5 byte-for-byte;
the 0.3.0 `remove --version` behavior the docs now describe). Found: a
`docs/cli.md` sentence contradicting criterion 2 (fixed), and
`[ask-user]` a paired produced file whose version needs a newer reader
counted `intact` (resolved: now `not fully checked`, exit 3; see the
last unattended decision). Test-first: red `AssertionError: []` and
`assert 0 == 3`, then green. TODO gains the same issue for recipe
inputs (spec 0036 behavior, unchanged here). The plan's pass-2 test
line "newer version is a 'not checked' note" is superseded by that
decision.

## Standing decisions

- Unattended run authorized by Brian (2026-12-12): "yes, draft spec
  0037, run unattended". As for spec 0036: the orchestrator approves
  the spec and the plan on its recommendations, resolves `[ask-user]`
  and `[DECISION NEEDED]` items the same way, and logs each under
  `## Unattended decisions`. It stops for commit approval and for any
  question only the owner can answer. The > 5 files rule is covered by
  this consent. No commits, pushes, or PRs without Brian's approval.

## Unattended decisions

- **Q:** Scope of spec 0037. **Chose:** pairings and `pair test` on
  produced versions only; aux storage, license files, and the lineage
  walk to 0038; `views` to 0039. **Alternatives:** all five deferred
  items in one spec (the 0036 TODO entry's plan); or pairings plus the
  lineage walk. **Why:** the code survey put pairings alone at about 14
  source files; aux storage and license files must share one recipe
  schema bump and its identity fix, so they move together; `views`
  touches nothing else. **Files:** this spec, TODO. **Reverse:** fold
  0038's criteria back in. — kept
- **Q:** Where a produced pairing is filed. **Chose:**
  `pairings/@NAMESPACE/NAME/<id>/`, the version only in the pins.
  **Alternatives:** a `v<N>/` directory level. **Why:** keeps the
  two-level walk every marker-4 tool already does, and `pair test`'s
  three-part qualified id; a `v1/` level would read as a pairing to
  older tools. **Files:** `pairings/paths.py`. **Reverse:** move
  directories; no pairing is written before this ships. — kept
- **Q:** How older tools meet a produced pairing. **Chose:**
  `pairing.json` schema 2 with `min_reader_version` 2, written only
  when a pairing holds a produced file. **Alternatives:** always write
  2 (hub pairings would lock out older tools for no reason); no bump
  (older tools would call the file corrupt). **Why:** the same rule as
  marker 4: raise only when the content needs it. **Files:**
  `pairings/models.py`. **Reverse:** write schema 1 with a tolerated
  extra field, accepting the corrupt report. — kept
- **Q:** How `--file` names a produced file. **Chose:** `v<N>/PATH`
  inside a produced `MODEL_ID`, full `@NAMESPACE/NAME/v<N>/PATH`
  otherwise. **Alternatives:** always the full form. **Why:** mirrors
  the hub rule (a path inside `MODEL_ID` is relative). **Files:**
  `pairings/inputs.py`. **Reverse:** require the full form. — kept
- **Q:** D1, where the shared produced-file resolver lives. **Chose:**
  keep `check_produced_input` in `produced/chain_inputs.py`; move its
  two `pairings` imports to a new leaf `pairings/file_entries.py`,
  re-exported from their old homes. **Alternatives:** move the
  resolver into `pairings/` (moves admit code, larger diff); a
  function-local import (hidden dependency). **Why:** smallest acyclic
  change, one resolver for admit and pairings. **Files:**
  `pairings/file_entries.py`, `produced/chain_inputs.py`.
  **Reverse:** move the resolver later; behavior is unchanged. — kept
- **Q:** D2, `status` cell granularity for produced rows. **Chose:**
  per version row. **Alternatives:** per id (every version would carry
  the same mark). **Why:** a pairing pins one version; marking others
  would claim a proof they do not have. **Files:**
  `cli/status_sources.py`, `cli/archive_cmds.py`. **Reverse:** compute
  the cell per id. — kept
- **Q:** D3, a produced file changed or gone at `pair test` time.
  **Chose:** exit 5 naming the target, the hub rule. **Alternatives:**
  exit 2 as `pair add` uses for a missing input. **Why:** at test time
  the pairing exists; a change under it is integrity, not bad input.
  **Files:** `loadtest/paired_files.py`. **Reverse:** remap to 2. — kept
- **Q:** D4, the `views` skip text that promises spec 0037. **Chose:**
  fix it here to name 0039 (two lines plus its test). **Alternatives:**
  leave it for 0039. **Why:** the text is wrong the moment this merges.
  **Files:** `views/sources.py`, its test. **Reverse:** revert the
  string. — kept
- **Q:** Exit codes in criterion 3, which first said "exit 2" for
  every refusal. **Chose:** the hub rule (2 bad input, 5 drift or
  recipe mismatch, 1 newer). **Alternatives:** 2 for all. **Why:**
  matches `pair add` on hub files and `check_produced_input`, which
  already returns these codes. **Files:** this spec. **Reverse:** remap. — kept
- **Q:** Package version. **Chose:** 0.4.0, because `pairing.json`
  gains schema 2. **Alternatives:** 0.3.1. **Why:** the release rule
  bumps MINOR when the archive format changes. **Files:**
  `pyproject.toml`, `uv.lock`. **Reverse:** set 0.3.1 before tagging. — kept
- **Q:** Review round 1 `[ask-user]`: a 0.3.0 host's `remove @NS/NAME
  --version N` does not read `pairings/`, so it deletes a paired
  produced version at exit 0 (reproduced by the adversarial reviewer);
  criterion 13 and the docs said older tools fail closed. **Chose:**
  correct criterion 13 and the docs (cli.md, README, data-structures)
  to say a 0.3.0 host's `remove --version` does not check pairings and
  will delete a paired version, so upgrading every host first is
  required for safety; keep no marker bump. **Alternatives:** raise
  the archive marker on the first produced pairing so 0.3.0 refuses the
  archive (reverses this spec's non-goal). **Why:** 0.3.0 was never
  tagged or released; its only installs are the owner's hosts, which
  are upgraded in the same step as the merge; a marker bump would lock
  0.3.0 out of reading the whole archive to close a window that exists
  only between merge and upgrade. **Files:** this spec, `docs/cli.md`,
  `README.md`, `docs/data-structures.md`. **Reverse:** add marker 5
  (min reader 5) written by `pair add` on the first produced pairing. — kept
- **Q:** Review round 2 `[ask-user]`: `verify` counts a paired produced
  file whose version needs a newer reader as `intact` (a note only), so
  `verify --repo <hub id>` exits 0 without having checked it.
  **Chose:** route that case into the pairing's `unchecked` list, so
  the pairing prints `not fully checked` and `verify` exits 3, as for a
  hub pairing whose commit git cannot check. **Alternatives:** keep the
  note and reword the docs. **Why:** a label must claim only what was
  checked; hosts on different versions sharing one archive is the case
  criterion 13 is about. The same pattern for recipe inputs under
  `verify --repo @other` (spec 0036) is left unchanged and queued in
  TODO. **Files:** `verify/pairings.py`, its test, `docs/cli.md`.
  **Reverse:** return it to `notes`. — kept
