# 0036 — Produced Artifacts: Admit Models You Made

**Status:** shipped (PR #97)
**Last updated:** 2026-12-12
**Depends on:** 0031, 0033

## Goal

Let the owner archive a model they made themselves (a quant, an
abliterated or derisked variant, a merge, a fine-tune) beside the hub
models, with the same fixity, locking, and verification, and with a
recipe that says how it was made. This is follow-on 1 of
[ADR 0006](../adr/0006-produced-artifacts.md), first half: the
`@<namespace>/<name>` id class, immutable versions under `v<N>/`, the
recipe, an `admit` command that checks the recipe and then hashes, locks,
and records the outputs, and the guards that keep the rest of the tool
correct around the new id class (`pull` refuses `@` ids, `remove` refuses
to break a recipe's inputs, older tools stop at the archive marker
instead of misreading `@` directories). The tool never produces anything
(ADR 0006 rule 8): the owner's quantizer or trainer has already run, and
`admit` starts when the outputs exist. Commands follow the agent-first
contract of [ADR 0005](../adr/0005-agent-first-command-contract.md)
(`--json`, `--plan`, no prompts), and every structure is versioned with
pinned cross-links (ADR 0004 rule 12).

Why now: today only hub downloads can enter the archive, so the models
the owner depends on most, their own, are the ones it cannot protect.
And if the hubs go away, new models have to be made from archived ones;
each needs a checkable chain back to the hub-verified original.

## Success criteria

1. **Command shape.**
   `admit @NAMESPACE/NAME --output LOCAL:ARCHIVED ... --input PATH ...
   --tool URL@SHA (--command TEXT | --command-file FILE)
   [--config FILE ...] [--aux FILE ...]
   [--reproducible deterministic|nondeterministic|unknown]
   [--note TEXT] [--plan] [--json] [ARCHIVE]`.
   `ARCHIVE` falls back to `LLM_PRESERVER_ARCHIVE`. The command never
   prompts. `--json` writes one envelope with schema
   `llm-preserver.admit/1`. Exit codes follow the `pair` commands: 0
   admitted (or an identical version already exists), 2 input problems,
   5 an archived input that no longer matches its record (5 wins over
   2), 1 archive faults, 3 local environment or write failures and a
   concurrent `admit` of the same id, 4 when pinning the tool's
   submodule closure needed a fetch that failed (the version is still
   admitted, as `pair add` does), 130 / 129 / 143 on interrupt and
   signals with nothing left half-written.
2. **The id.** `@NAMESPACE/NAME`: both parts follow the hub id component
   rule (`ID_COMPONENT_RE`: a letter or digit, then letters, digits,
   `.`, `_`, `-`). Anything else is refused at exit 2 naming the rule.
   An id that differs from an existing `@` id only by case is refused
   on every filesystem, naming the archived spelling, because archives
   are copied to case-insensitive shares.
3. **Inputs** (`--input`, repeatable, at least one). Each names an
   archived model file the way `pair add --file` does
   (`OWNER/REPO/PATH`), or a file of an admitted produced version
   (`@NAMESPACE/NAME/v<N>/PATH`). Each must be in its record with a
   SHA-256 and on disk as a regular file of the recorded size (size,
   not a re-hash, as for `pair add`). A file missing or resized is
   exit 5; one not in its record, or recorded without a SHA-256, is
   exit 2. The recipe pins each input by SHA-256; an input from a
   produced version also pins that version's recipe SHA-256, and that
   version's `recipe/recipe.json` is re-hashed (it is small): a
   mismatch is exit 5. An unknown version is exit 2; an input version
   this tool is too old to read stops the run at exit 1 ("upgrade
   llm-preserver"), as the `pair` commands do for a newer file. The
   same input twice is refused.
4. **Tool** (`--tool URL@SHA`, exactly one). A declared source and a
   full 40-hex commit already fetched, checked exactly as `pair add`
   checks `--engine` / `--commit` (refusals name `sources add` or
   `sources sync` in `next`), then pinned with `sources pin` exactly as
   `pair add` pins its engine, so a later sync or gc never loses a
   recipe's commit.
5. **Command** (`--command TEXT` or `--command-file FILE`, exactly one):
   stored verbatim (a file minus one trailing newline), UTF-8, at most
   1 MiB, never parsed.
6. **Configs** (`--config FILE`, repeatable): files the command read (a
   merge config, a quantization recipe, a training config), copied into
   the version's `recipe/configs/` under their base names. Each is
   UTF-8 text of at most 1 MiB; two with the same base name are refused.
   Every reader of a version accepts whatever `admit` accepted: the
   recipe and config read limits are at least the admit limits, and a
   recipe whose bytes would exceed the recipe read limit is refused at
   exit 2, naming `--command` / `--note`.
7. **Auxiliary inputs** (`--aux FILE`, repeatable): an imatrix, a
   calibration set, training data. Each is hashed and recorded by base
   name, SHA-256, and size, and marked `stored: false`; nothing is
   copied (ADR 0006 rule 3; storing a copy is spec 0037's). Two with
   the same base name are refused, as for `--config`.
8. **Reproducibility** (`--reproducible`): one of `deterministic`,
   `nondeterministic`, `unknown`; default `unknown`. Recorded, never
   checked (ADR 0006 rule 7).
9. **Secret scan.** The command text, the note, and every config pass
   the secret scan `pair add` uses; a hit refuses at exit 2 naming the
   input and line, never the value.
10. **Outputs** (`--output LOCAL:ARCHIVED`, repeatable, at least one;
    split at the last `:`). Two `ARCHIVED` paths that differ only by
    case in any component, or where one is a directory prefix of
    another, are refused at exit 2. `LOCAL` is a regular file (a symlink is
    refused); `ARCHIVED` is its path inside the version: `<fmt>/<file>`
    at least, where `<fmt>` is a format the record schema already knows
    (`gguf`, `hf-snapshot`, `mlx`). The record gets one artifact per
    format directory used. The same `ARCHIVED` twice, or a path
    `FileEntry` would refuse (absolute, `..`, control characters, a
    tool-owned name), is refused at exit 2.
11. **All checks first, all at once.** Every input above is checked
    before anything is copied, and a refusal lists every problem, each
    naming its flag, with nothing written (the `pair add` contract).
12. **Versions.** A new admission lands at
    `models/@NAMESPACE/NAME/v<N>/`, `N` one more than the highest
    existing version (1 for the first). Each version holds its
    `model-record.json`, `MODEL-RECORD.md`, `recipe/recipe.json`,
    `recipe/configs/`, and the output files under their format
    directories, plus a `manifest-sha256.txt`. A version is assembled
    in staging (`.staging/@NAMESPACE/NAME/`) and appears in the archive
    by one rename, complete or not at all; a concurrent `admit` of the
    same id is refused at exit 3, not interleaved. A run killed
    outright can leave its staging directory; it is never deleted
    automatically, and the next `admit` names it. Versions are never
    rewritten (ADR 0006 rule 10).
13. **Identical re-admission is a no-op.** When an existing version has
    the same recipe content and the same output paths and hashes,
    `admit` reports it (exit 0, `already_admitted`) and writes and
    copies nothing: the local outputs are hashed in place and compared
    first. "The same recipe content" compares the inputs and their pins,
    the tool and its pin, the command, configs, auxiliary inputs,
    reproducibility, and the note; it ignores every reference's schema
    stamp (each input file's, each input version's, and the tool
    commit's `target_schema_version`) and the input license text, which
    change when an input record is re-saved or a later tool writes a
    newer `sources.json` format, so neither a record upgrade nor a tool
    upgrade duplicates a version. The match confirms the archived
    outputs by existence and size, not by re-hashing them, so an
    already-admitted result puts `verify --repo @NAMESPACE/NAME` in
    `next`. A matching version whose outputs are missing or resized is
    not "already admitted": a new version is written and the result
    names the damaged one, with `verify` in `next`. Different recipe
    content or different output bytes always make a new version.
14. **The recipe** (`recipe/recipe.json`) carries its own
    `schema_version` and `min_reader_version` (ADR 0004 rule 12, read by
    the shared reader verdict), the pinned inputs, the tool reference,
    the command, the configs with their SHA-256s, the auxiliary inputs,
    `reproducible`, the note, and the license of every input model as
    its record states it (ADR 0006 rule 6; carried, never judged). For
    an input from a produced version, that version's recipe licenses
    are carried forward, each marked as coming through that version.
    The canonical bytes are exactly the bytes of `recipe/recipe.json`:
    sorted-key, two-space-indented, ASCII-escaped JSON plus a newline
    (the `pairing.json` writer's form), with every list sorted. The
    recipe holds no timestamp, version number, id, output list, or
    local path, so the same recipe always hashes the same. That
    SHA-256 is the version's identity with `N`, and the version's
    record stores it; the recipe does not contain its own hash.
15. **The record.** Each version's record marks its artifacts and files
    with provenance `produced`, names the version and the recipe
    SHA-256, and is otherwise a model record every reader already
    understands (files, sizes, SHA-256s). Outputs are hashed from the
    copy in staging, not from `LOCAL`, and locked (`a-w`) like pulled
    payload.
16. **Archive marker.** The first `admit` raises the marker to 4 with
    `min_reader_version` 4, so a tool that does not know `@` directories
    refuses the archive with "upgrade llm-preserver" instead of
    reporting them as drift or crashing. `--plan` checks the marker and
    raises nothing. The marker-3 bytes this tool writes for an archive
    with no produced artifacts are unchanged.
17. **`--plan`** runs every check of criteria 2 to 11 and reports the
    version it would write (id, `N`, recipe SHA-256, outputs with sizes)
    without hashing outputs, copying, or raising the marker. It does
    hash `--aux` files, which the recipe SHA-256 needs. When an existing
    version has the same recipe SHA-256 it says so
    (`matches_recipe_of`) and that the real run compares output hashes.
    Its envelope says nothing was written.
18. **The rest of the tool reads produced versions.**
    - `status` lists each version as `@NAMESPACE/NAME v<N>` with its
      size and state.
    - `show @NAMESPACE/NAME` prints every version: recipe SHA-256,
      inputs, tool URL and commit, command, configs, auxiliary inputs
      (with "not stored"), reproducibility, input licenses, files.
    - `verify` (whole archive and `verify --repo @NAMESPACE/NAME`) re-hashes
      every output file, checks the recipe file against the recorded
      SHA-256 and each stored config against the recipe, reports
      unrecorded files inside a version, and reports a recipe input that
      is no longer archived with its pinned SHA-256 or a tool commit no
      longer in `sources/`. All of these are drift (exit 5). Unlike a
      hub model, where an unrecorded file is only reported, a version
      never changes, so anything unrecorded inside it is drift.
      `verify` never rewrites anything inside a version, the manifest
      included. A newer recipe or record is reported, not checked.
      Anything under `models/@NAMESPACE/` that is not a valid id or a
      `v<N>` version directory (a copied `v2 copy/`, a loose file, a
      symlink) is drift too. The one exception is an OS metadata file
      (`.DS_Store`, `Thumbs.db`, or any name starting with `._`),
      inside a version at any depth or loose under
      `models/@NAMESPACE/` or `models/@NAMESPACE/NAME/`: `verify`
      names it on a `note:` line and it does not change the exit code.
      Removing a version removes such files with it.
    - `migrate` (in place and `--to`) skips `@` directories, which are
      already in the current layout; `migrate --to` no longer crashes on
      one.
    - `views` skips `@` ids with a reason naming spec 0037.
19. **`pull` refuses `@` ids** at exit 2 before any hub call, saying the
    id is a produced artifact and naming `admit`.
20. **`remove` keeps recipes whole.**
    - `remove` refuses (exit 2) to remove a hub model's files, or the
      whole model, while a produced version's recipe pins any of them,
      naming the version, as it refuses paired files.
    - `remove @NAMESPACE/NAME --version N` removes one whole version
      (record, recipe, files), refused while another version's recipe
      pins it; removing the last version removes the empty directories
      above it. Without `--version`, an `@` id is refused at exit 2
      naming the flag; `--version` on a hub id is refused at exit 2.
      File patterns inside a version are refused; versions change only
      by being removed whole.
    - An unreadable or newer recipe makes `remove` stop at exit 1,
      as an unreadable pairing does.
21. **Docs.** `docs/cli.md` gains an `admit` section (flags, checks,
    exit table, the version layout, an example of admitting a GGUF
    quant made with llama.cpp's `llama-quantize`) and the `status`,
    `show`, `verify`, `remove`, and `pull` changes;
    `docs/data-structures.md` gains the `@` tree, the recipe schema,
    the record fields, and marker 4 in the version history; README's
    command list gains `admit`.

## Non-goals

- **Pairings and `pair test` on produced artifacts** (the `produced`
  reference kind in `pairing.json`): spec 0037. `pair add` keeps
  refusing `@` paths at exit 2 until then.
- **Storing auxiliary inputs and copying license files** (ADR 0006
  rules 3 and 6, second half): spec 0037.
- **A lineage walk in `show`** beyond listing a version's direct
  inputs: spec 0037.
- **`views` for produced artifacts:** spec 0037 or later.
- **The reproduction check** (ADR 0006 follow-on 2).
- **ADR 0002's `parent_models` / `artifact_type` fields** (spec 0016,
  still draft): the recipe's inputs carry the lineage for now.
- **A tool patch** (`--patch` against the tool commit), cut from spec
  0033 for the same reason: no real recipe has needed it yet.
- **Moving or hard-linking outputs instead of copying.** The archive is
  often a different filesystem; copy, hash, lock.
- **Engine binaries and container images.** ADR 0004's boundary stands:
  engines are rebuilt from archived source. This also corrects the
  candidate line of the TODO item "A tested engine is not in the
  archive", which named ADR 0006 as the fix (PR #96).

## Notes

- **Older tools.** Without the marker bump, a tool from before this
  spec walks `models/@ns/` like a creator directory: `verify` reports
  the version directories as drift, and `migrate --to` crashes on the
  id. Raising `min_reader_version` to 4 on the first `admit` makes them
  stop with "upgrade" instead. Every host using the archive upgrades
  before (or right after) the first `admit`.
- `archive.iter_model_dirs` builds ids from any two-level directory
  without validating them, so `status` and `verify` already see `@`
  directories; the change is to read them correctly, not to start
  seeing them.
- The ADR 0004 rule 12 reference table already lists the `produced`
  kind (`@namespace/name` + version, pinned by recipe SHA-256);
  `references.py` refuses it until a spec uses it. This spec uses it
  for recipe inputs from produced versions; pairings follow in 0037.
- **Record schema 7.** `produced` provenance and the version block
  bump the record schema to 7. Every record this tool re-saves is
  stamped 7, so a host that has not upgraded shows "newer record
  schema" on hub records too, the same precedent as the v5 and v6
  bumps.
- **Release.** A new command and an archive format change make this a
  MINOR bump: `pyproject.toml` goes to 0.3.0. Tagging stays the
  owner's.
- Today's `save_record` is not atomic. A version is written as a whole
  directory by rename, so the record inside it needs no atomic write
  of its own.

## External references

- llama.cpp `llama-quantize` usage, for the `docs/cli.md` example only:
  https://github.com/ggml-org/llama.cpp/tree/master/tools/quantize
  (MIT). Retrieve in-session during the docs pass and pin the date; if
  it cannot be fetched, the example names only flags shown in the
  retrieved README.

## Approved implementation plan

**Approved:** 2026-12-12 (unattended, under Brian's standing consent;
see `## Unattended decisions`). The planner's output, content unchanged,
lists compacted; its read-back gaps are folded into the criteria above,
and D1 / D2 are resolved as logged below.

### Files to touch

New (all under 300 lines):

- `produced/__init__.py`; `produced/ids.py` (`ProducedId` parse of
  `@NS/NAME`, version-dir regex `v[1-9][0-9]*`, `produced_dir`,
  `version_dir`, `existing_versions`, `staging_leaf` =
  `.staging/@NS/NAME`, casefold conflict check generalized from
  `pairings/inputs._archived_spelling`).
- `produced/recipe.py` (`RECIPE_SCHEMA_VERSION = 1`; `Recipe`,
  `RecipeInput{file: Reference(model-file), version: Reference(produced)
  | None}`, `RecipeConfig`, `RecipeAux{stored: Literal[False]}`;
  `canonical_bytes()`, `recipe_sha256()`, `load_recipe()` gated by
  `file_versions.reader_verdict`, mirroring `pairings/models.load_pairing`).
- `produced/request.py` (`AdmitRequest`, `AdmitResult.to_dict`).
- `produced/input_checks.py` (hub inputs through
  `pairings/inputs.RecordBook` + `find_file_entry`; produced inputs
  through a version-record lookup; size checks through the extracted
  `check_entry_on_disk`; duplicates refused; licenses collected).
- `produced/checks.py` (id, outputs, command via generalized
  `read_launch`, configs, aux hashing, `--reproducible`; reuses
  `pairings/checks.check_secrets` and `pairings/commits.check_commits`).
- `produced/stage.py` (under `sources/store.hold_claim`, build
  `.staging/@NS/NAME/admit-<pid>/`, copy + fsync, hash the staged copy
  through late-bound `hashing.sha256_of`, lock, write configs and
  recipe, `save_record` + `write_manifest` last, raise marker,
  `lexists(final)` check, `os.rename`, fsync parent; `finally` sweep with
  `file_locks.unlink_locked`).
- `produced/admit.py` (gates, collected `Findings`, recipe build,
  identical match, plan result, stage).
- `produced/marker.py` (`require_produced_layout`,
  `raise_marker_for_produced`).
- `produced/walk.py` (`iter_produced_versions`, `produced_summaries`).
- `produced/index.py` (`scan_recipes`, modelled on
  `pairings/index.scan_pairings`).
- `records/produced_info.py` (`ProducedInfo{version, recipe_sha256,
  recipe_schema_version}`).
- `verify/produced.py`; `remove/recipe_guard.py`; `remove/produced.py`.
- `cli/admit_cmd.py`; `cli/show_produced.py`;
  `cli/verify_cmd/produced.py`; `cli/remove_produced.py`.

Changed:

- `archive_marker.py`: `SCHEMA_VERSION = 4`, `SOURCES_MARKER_VERSION = 3`,
  `PRODUCED_MARKER_VERSION = 4`; `marker_content` uses an explicit
  min-reader table `{3: 2, 4: 4}`; sources raise / check use 3.
- `archive.py`: `init_archive` writes marker 3; `iter_model_dirs` skips
  `@` creator dirs; `real_subdirs` public (old name kept).
- `records/common.py` (`Provenance` gains `produced`),
  `records/schema.py` (`ModelRecord.produced`, `RECORD_SCHEMA_VERSION =
  7`), `render.py` (a "Produced" line).
- `references.py`: `produced` kind; `model-file` targets accept
  `@NS/NAME/v<N>/PATH` through `parse_file_target()`;
  `split_model_file_target` stays hub-only.
- `pairings/models.py` (`PairedFile` refuses `@` until 0037),
  `pairings/checks.py` (extract `check_entry_on_disk`; generalize
  `read_launch`), `verify/pairings.py` (helpers made public),
  `cli/sources_cmd/output.py` (`interrupted=` message).
- `cli/__init__.py`, `cli/archive_cmds.py`, `cli/show_cmd.py`,
  `cli/verify_cmd/command.py`, `cli/remove_cmd.py`, `remove/plan.py`,
  `remove/models.py`, `remove/execute.py`, `cli/pull_cmd.py`,
  `views/sources.py`.
- Not touched: `views/ollama.py`, `archive_status.py`.
- Docs: `docs/cli.md`, `docs/data-structures.md`, `README.md`,
  `TODO.md`, `AGENTS.md`, `docs/session-notes.md`; `pyproject.toml`
  0.3.0 + `uv.lock`.
- Retargeted tests: `tests/test_archive_schema.py`,
  `tests/test_archive_marker_gates.py`, `tests/test_records_v6.py`,
  `tests/test_references.py:72`.

### Order of operations

Each pass: test-first (red shown), implement, `/review-check`. Shared
fixtures in a new `tests/produced_shapes.py` (`produced_shelf` on
`pairing_shapes.shelf`, `admit_request`, `admit`, `refused`,
`make_output`, `version_path`, `read_recipe`, `plant_newer_recipe`,
`hand_laid_version`); `tests/conftest.py` unchanged. CLI asserts use
`click.unstyle(result.output)`; no line counts through
`combined_output`.

1. **Walking skeleton** (criteria 1-5, 10-12, 14-16, migrate bullet of
   18): `test_produced_ids.py`, `test_recipe.py`, `test_records_v7.py`,
   marker/schema edits, `test_admit.py`, `test_cli_admit.py`,
   `test_produced_hub_walks.py`.
2. **Admit widened** (6-9, 13, 17, claim, signals, tool pin):
   `test_admit_recipe_inputs.py`, `test_admit_secrets.py`,
   `test_admit_plan.py`, `test_admit_idempotent.py`,
   `test_admit_interrupt.py`, case-conflict case in `test_admit.py`.
3. **Produced inputs** (3, second half): `test_references.py` edits,
   `test_admit_chain.py`, a `test_pairings_model.py` case, a
   `test_cli_pair.py` case.
4. **Readers** (18 status/show/views, 19): `test_cli_status_produced.py`,
   `test_cli_show_produced.py`, `test_views_sources.py` edit,
   `test_cli_pull_produced.py`.
5. **Verify** (18 verify): `test_verify_produced.py`,
   `test_cli_verify_produced.py`.
6. **Remove** (20): `test_remove_recipes.py`,
   `test_cli_remove_produced.py`.
7. **Docs and close-out** (21): fetch the `llama-quantize` README
   in-session, pin date and license; docs sweep (grep `0036`, `admit`,
   `marker`, `schema 3`); TODO correction; version bump; close-out.

### Risks

- Marker bytes: an explicit min-reader table, or marker 3 loses
  `min_reader_version` and `init` stamps 4. Both retargeted schema
  tests pin this.
- Record schema 7 stamps every re-saved record (v5/v6 precedent).
- `os.rename` onto an existing empty directory succeeds on Linux: check
  `lexists(final)` under the claim.
- A SIGKILL leaves `.staging/@NS/NAME/admit-<pid>/`: listed by
  `verify --staging`, named by the next admit, never auto-deleted.
- Large outputs are read twice (copy, hash); ENOSPC is exit 3 with
  staging swept; one progress event per output copy and hash on stderr.
- `verify/pairings.py` is at 238 lines: rename helpers only.

### Out of scope

Pairings, `pair test`, `views` on produced artifacts; aux storage;
license files; lineage walk; reproduction check; `parent_models` /
`artifact_type`; `--patch`; move or hardlink of outputs; engine
binaries; `discover`; `verify --staging --repo @...` validation;
manifest refresh inside versions; `views/ollama.py`; `archive_status.py`.

## Phase handoff

**Pass 1 test-first (2026-12-12).** New: `tests/produced_shapes.py`,
`tests/test_produced_ids.py`, `tests/test_recipe.py`,
`tests/test_records_v7.py`, `tests/test_admit.py`,
`tests/test_admit_checks.py` (split from `test_admit.py` for the line
cap), `tests/test_cli_admit.py`, `tests/test_produced_hub_walks.py`.
Retargeted: `tests/test_archive_schema.py`,
`tests/test_archive_marker_gates.py`, `tests/test_records_v6.py` (two
constant-equals-literal tests dropped; `test_records_v7.py` covers
them). Red, re-run by the orchestrator: 113 failed, 37 passed; 100
`ModuleNotFoundError` on the planned `llm_preserver.produced` /
`records.produced_info`, 5 CLI usage errors (no `admit` yet), 3
`ArchiveError` (today's gates refuse marker 4), and record-stamp
`assert 6 == 7`. Rejected-value search: `RECORD_SCHEMA_VERSION ==`,
`record_schema_version == N`, `schema_version == N`,
`min_reader_version == N`, `SCHEMA_VERSION`; kept `test_archive.py:25`
(init still writes 3) and the sources-raise-to-3 asserts.
`migrate --to` must name each skipped `@` id as "not copied"
(orchestrator ruling, logged below).

**Pass 1 implemented (2026-12-12).** New `produced/` package (`ids`,
`recipe`, `request`, `checks`, `input_checks`, `stage`, `admit`,
`marker`), `records/produced_info.py`, `cli/admit_cmd.py`; changed
`archive_marker.py` (explicit min-reader table, marker-3 bytes
unchanged), `archive.py` (`@` dirs skipped by `iter_model_dirs`),
records (schema 7, `produced` provenance), `render.py`,
`pairings/checks.py` (`check_entry_on_disk`, generalized `read_launch`),
`pairings/problems.py`, `cli/migrate_cmd/preview.py` ("not copied").
Deviations: the `produced` reference kind moves to pass 3 (its test
retarget is there); the tool pin stays in pass 2 as planned;
`produced_ids()` added to `ids.py` early for `migrate --to`. One test
assert was self-contradicting (`str(tmp_path)` absent from a recipe
whose `file://` tool URL lives under `tmp_path`); the orchestrator
retargeted it to the outputs' local directories, its intent. Gate:
lint, format, mypy (also `--platform linux`), deps; 3778 passed, 15
skipped. Passes 2 and 3 run as one test-first / implement round (both
widen `admit`).

**Passes 2+3 test-first (2026-12-12).** New:
`tests/test_admit_recipe_inputs.py`, `tests/test_admit_secrets.py`,
`tests/test_admit_plan.py`, `tests/test_admit_idempotent.py`,
`tests/test_admit_interrupt.py`, `tests/test_admit_chain.py`; edited
`tests/produced_shapes.py`, `tests/test_admit.py` (casefold, tool pin,
exit 4), `tests/test_cli_admit.py`, `tests/test_references.py` (line 72
retargeted: `produced` no longer refused), `tests/test_pairings_model.py`,
`tests/test_cli_pair.py`. Red, re-run by the orchestrator: 49 failed, 82
passed; causes: `AdmitRequest` lacks `configs` / `aux` /
`reproducible`, `Reference` refuses the `produced` kind and `@` file
targets, secret and casefold refusals not raised, chain inputs "not
supported yet", tool not pinned, exit 0 where 4 is due. 13 tests pin
current behavior (interrupts, held claim, hub-only target split, `pair
add` refusing `@`). Rulings for points the tests leave open are logged
under `## Unattended decisions`.

**Passes 2+3 implemented (2026-12-12).** New `produced/recipe_checks.py`,
`chain_inputs.py`, `checked_input.py`, `existing.py`; changed
`produced/admit.py` (secret scan, tool pin via `pin_source`),
`stage.py`, `request.py`, `checks.py`, `ids.py` (namespace-aware
casefold), `marker.py`, `input_checks.py`, `references.py` (`produced`
kind, `parse_file_target`), `pairings/models.py` (`PairedFile` refuses
`@`), `cli/sources_cmd/output.py` (`interrupted=`), `cli/admit_cmd.py`.
Gate re-run by the orchestrator: lint, format, mypy (also linux), deps;
3836 passed, 15 skipped. Left for the review round: the identical
check runs after outputs are copied into staging (a large identical
re-admission copies before discarding); `--aux` accepts duplicate base
names; an input version whose recipe is newer is exit 2 with "upgrade"
(the `pair` commands use exit 1 for a newer file); no per-output
progress events yet.

**Passes 4+5 test-first (2026-12-12).** New:
`tests/test_cli_status_produced.py`, `tests/test_cli_show_produced.py`,
`tests/test_cli_pull_produced.py`, `tests/test_verify_produced.py`,
`tests/test_cli_verify_produced.py`; edited `tests/test_views_sources.py`
and `tests/produced_shapes.py`. Red, re-run by the orchestrator: 45
failed, 12 passed; causes: the planned `verify.produced` missing, `show`
and `verify --repo` refusing `@` as malformed, no `@` rows in `status`,
`pull` reaching the hub, no views entry. Two tests pin current hub
behavior and pass. Rulings for the open points are logged below.

**Passes 4+5 implemented (2026-12-12).** New `produced/walk.py`,
`produced/index.py`, `verify/produced.py`, `verify/produced_files.py`
(a split for the line cap, not in the plan), `cli/show_produced.py`,
`cli/verify_cmd/produced.py`; changed `cli/archive_cmds.py`,
`cli/show_cmd.py`, `cli/verify_cmd/command.py`, `cli/pull_cmd.py`,
`views/sources.py`, `verify/pairings.py` (helpers made public, length
unchanged), `archive.py` (`summarize_model_dir` public). Choices: verify
exits 5 for problems, else 3 when a commit could not be checked, else 1
for a newer version (the pairing precedent); a recipe input whose pinned
bytes survive only as a superseded copy is a note, not a problem; `show`
exits 1 for an unknown `@` id, as for an unknown hub model. Gate re-run
by the orchestrator: static checks clean; 3883 passed, 15 skipped.

**Pass 6 test-first (2026-12-12).** New `tests/test_remove_recipes.py`,
`tests/test_cli_remove_produced.py`. Red, re-run by the orchestrator: 24
failed, 2 passed (unpinned hub files stay removable); causes: the
planned `remove.produced` missing, `plan_removal` not reading recipes,
no `--version` option, `@` ids refused as malformed.

**Pass 6 implemented (2026-12-12).** New `remove/recipe_guard.py`,
`remove/produced.py`, `cli/remove_produced.py`; changed `remove/plan.py`
(recipe guard after the pairing guard), `remove/models.py`
(`RemovePlan.version`), `remove/execute.py` (prunes an empty `@NS`),
`cli/remove_cmd.py` (`--version`; the Ctrl-C rerun line carries it).
Notes: `--version 0` is exit 2; pairing checks are skipped for a
version removal (pairings cannot name `@` files until 0037); admit
staging is not cleared by a version removal (it is per id).

**Pass 7 docs (2026-12-12).** `docs/cli.md` (`## admit`, with a
`llama-quantize` example from its README, retrieved 2026-12-12, MIT;
`status`, `show`, `verify`, `remove`, `pull`, `migrate`, `views`
updates), `docs/data-structures.md` (the `@` tree, recipe schema,
record v7, `produced` reference kind, marker 4 history),
`docs/what-to-archive.md`, `README.md`, `TODO.md` (engine-build item
corrected: rebuild from archived source, engine builds would need a new
ADR; next spec 0037; produced-artifacts remainder), `pyproject.toml`
0.3.0 and `uv.lock` (version line only). Gate after pass 6, re-run by
the orchestrator: static checks clean; 3909 passed, 15 skipped.
Hygiene grep over the branch: clean. Review round 1 launched (reviewer
and reviewer-adversarial, in parallel).

**Review round 1 (2026-12-12).** Reviewer and reviewer-adversarial, in
parallel. Reproduced by the adversarial reviewer: an identical
re-admission over a damaged version reported "already admitted" and kept
the damage; a record re-save (schema stamp 7) or a license spelling
change made an identical re-admission write a duplicate version. Also
found: admit limits (1 MiB) above the reader limits (1,000,000 bytes),
so an admitted config or recipe could be unreadable and make `remove`
fail closed archive-wide; overlapping and case-variant output
directories passing checks; `--plan` calling a live admit's staging
"killed"; publish-failure debris; a wrong noun in a verify message; a
dead alias; test gaps (ENOSPC, the `lexists` refusal, identical-run
envelope fields). Decisions are logged under `## Unattended decisions`;
criteria 3, 6, 7, 10, 13, and 18 updated.

**Review round 1 test-first (2026-12-12).** New
`tests/test_admit_size_limits.py`, `tests/test_admit_output_paths.py`,
`tests/test_admit_progress.py`, `tests/test_admit_write_failures.py`;
edited `tests/produced_shapes.py`, `test_admit_idempotent.py`,
`test_admit_interrupt.py`, `test_admit_chain.py`,
`test_admit_recipe_inputs.py`, `test_admit_checks.py` (the two 1 MiB
boundary tests moved to `test_admit_size_limits.py` and now read the
version back), `test_cli_verify_produced.py`, `test_verify_produced.py`.
Red: 27 failed, 103 passed, all behavior-level. A version directory that
appears after the checks is exit 3 (a local write failure), not 1.

**Review round 1 implemented (2026-12-12).** New `produced/match.py`
(identity projection and the in-place identical match) and
`produced/version_record.py` (split from `stage.py`); changed
`produced/` (stage, existing, recipe, checks, chain_inputs, admit,
request, recipe_checks, walk), `cli/admit_cmd.py`,
`cli/sources_cmd/output.py` (event text, callable interrupt text),
`cli/verify_cmd/produced.py`, `verify/produced.py`,
`verify/produced_files.py`, `verify/pairings.py` (message noun),
`pull_claim.py` (`holder_may_be_running`), `archive.py` (dead alias
removed), docs. Choices: recipe read limit 8 MiB (`MAX_RECIPE_BYTES`),
configs 1 MiB for admit and every reader; a recipe over 8 MiB is exit 2
naming `--command / --note`; a newer input version is a `note:` in
`verify` (the newer version itself is reported on its own); progress
events `output-copy` / `output-hash`, printed as `copying` / `hashing`
lines on stderr without `--json`; a damaged match is listed in
`data.damaged_matches` with `verify --repo` in `next`; strays print as
`not a produced id or version directory (drift)`.

**Review round 2 (2026-12-12).** A fresh reviewer-adversarial on the
round 1 fixes. Reproduced: the identity projection still kept the tool
reference's schema stamp, so a future `sources.json` schema bump would
make an identical re-admission write a duplicate version. Also raised:
macOS metadata files (`.DS_Store`, `._*`) inside a version read as
drift; a same-size corrupted archived output still counts as already
admitted; the admit interrupt text used the sources wording;
live-staging detection was half tested. No regressions found in
`sources`, `pair`, or `pull` from the shared `output.py` and
`pull_claim.py` changes. Fixes run test-first in one agent (small,
contained); decisions logged below.

**Review round 2 fixed and close-out (2026-12-12).** Tool schema stamp
out of the identity; OS metadata files are `verify` notes; every
already-admitted result puts `verify --repo` in `next`; admit interrupt
text; dead-holder and other-host staging tests. Final gate: lint,
format, mypy (also linux), deps clean; 3969 passed, 15 skipped. Brian
reconciled all 16 unattended decisions as kept and approved the
commit, push, and PR (#97). Owed after merge: upgrade every host, then
the first real `admit` (it raises the archive marker to 4).

## Standing decisions

- Unattended run authorized by Brian (2026-12-12): "draft spec 0036, run
  the loop, dont stop unless you need me to commit or have questions,
  otherwise take your recommendations". The orchestrator approves the
  spec and the plan on its recommendations, resolves `[ask-user]` and
  `[DECISION NEEDED]` items the same way, and logs each under
  `## Unattended decisions`. It stops for commit approval and for any
  question only the owner can answer. The > 5 files rule is covered by
  this consent. No commits, pushes, or PRs without Brian's approval.

## Unattended decisions

- **Q:** Scope of the first spec. **Chose:** admit, versions, recipe,
  marker bump, read support in status / show / verify / migrate, `pull`
  refusal, `remove` guard and whole-version removal; pairings, aux
  storage, license files, lineage walk, and views to 0037.
  **Alternatives:** all of ADR 0006 follow-on 1 in one spec; or admit
  only, without `remove`. **Why:** the ADR's follow-on 1 is Large; the
  remove side is in because a mistaken admission must be undoable
  without hand edits to the archive. **Files:** this spec.
  **Reverse:** move criteria between this spec and 0037. — kept
- **Q:** How older tools meet `@` directories. **Chose:** raise the
  marker to 4 with `min_reader_version` 4 on the first `admit`.
  **Alternatives:** no bump (older tools misreport drift and crash
  `migrate --to`); a separate `produced/` tree (rejected by ADR 0006).
  **Why:** a clear "upgrade" beats a false drift report on a shared
  archive. **Files:** `archive_marker.py`, `admit`. **Reverse:** drop
  criterion 16. — kept
- **Q:** Command shape. **Chose:** flags, like `pair add`, with
  `--output LOCAL:ARCHIVED`. **Alternatives:** a recipe JSON file as
  the only input. **Why:** one shape across the tool's record-making
  commands; an agent builds argv as easily as JSON. **Files:** the CLI
  module. **Reverse:** add `--recipe FILE` later as an alternative. — kept
- **Q:** Identical re-admission. **Chose:** no-op returning the
  existing version. **Alternatives:** always a new version. **Why:**
  matches `pair add`'s identical re-run, and an agent retrying after a
  dropped connection must not duplicate a 30 GB version. **Files:**
  admit core. **Reverse:** drop criterion 13. — kept
- **Q:** `--reproducible` default. **Chose:** `unknown`.
  **Alternatives:** required flag. **Why:** `unknown` is the honest
  value when the owner did not say. **Files:** admit CLI. **Reverse:**
  make the flag required. — kept
- **Q:** Spec approval. **Chose:** approved as drafted, with the
  planner's read-back gaps folded in (canonical recipe bytes, formats,
  exit 3 for a concurrent admit, `verify --repo`, `remove` without
  `--version`, plan versus identical, aux hashed by `--plan`, casefold
  on every filesystem, produced-input recipe re-hash, manifest,
  unrecorded files as drift). **Alternatives:** stop for Brian.
  **Why:** standing consent; each fold is the planner's stated
  assumption and none changes the goal. **Files:** this spec.
  **Reverse:** edit the criteria named. — kept
- **Q:** D1, pin the tool commit? **Chose:** pin with `sources pin` as
  `pair add` does; a failed closure fetch still admits and exits 4.
  **Alternatives:** check only. **Why:** a recipe whose tool commit a
  later gc could drop is not a checkable recipe. **Files:** admit core,
  `docs/cli.md` exit table. **Reverse:** drop the pin call. — kept
- **Q:** D2, licenses through a produced input. **Chose:** carry the
  input version's recipe licenses forward, each marked as via that
  version; version records keep `license: null`, and `status` does not
  flag it. **Alternatives:** carry nothing (a chain loses its terms).
  **Why:** ADR 0006 rule 6, licenses carry forward. **Files:**
  `produced/recipe.py`, `produced/input_checks.py`. **Reverse:** drop
  the forward copy. — kept
- **Q:** Plan approval. **Chose:** the planner's plan, recorded below,
  with D1 and D2 as above. **Alternatives:** rerun `/plan`. **Why:**
  the folds above are the plan's own assumptions, so the plan matches
  the updated spec. **Files:** this spec. **Reverse:** rerun `/plan`. — kept
- **Q:** `migrate --to` and `@` versions. **Chose:** they are not
  copied, and the output names each skipped id as "not copied".
  **Alternatives:** copy the `@` trees as they are; skip silently.
  **Why:** criterion 18 says "skips"; skipping silently would drop the
  owner's own models from the copy without a word. **Files:**
  `migrate/`, `tests/test_produced_hub_walks.py`. **Reverse:** copy the
  trees instead and drop the message. — kept
- **Q:** Open points from the pass 2+3 tests. **Chose:**
  `matches_recipe_of` is the integer version or null; an identical
  re-admission reports `already_admitted: true` with the existing
  version; a leftover staging directory is named on stderr and in
  `leftover_staging`, never deleted, exit unaffected; a `produced`
  reference's `target_schema_version` is the recipe schema version;
  casefold conflicts include the namespace; a chained recipe carries
  the hub licenses via the input version and adds no entry for the
  version itself; an invalid `--reproducible` is a library refusal
  (exit 2). **Alternatives:** leave each unpinned. **Why:** each is the
  reading closest to the criterion and to `pair add` precedent.
  **Files:** `produced/`, `cli/admit_cmd.py`. **Reverse:** per item. — kept
- **Q:** Open points from the pass 4+5 tests. **Chose:** a version's
  `status` size is its recorded outputs; a newer recipe or record in
  `verify` follows the newer-`pairing.json` precedent; `--quick` checks
  outputs by existence and size but always re-hashes the recipe and
  configs; a version manifest that no longer matches is drift;
  `verify --repo` with an unknown `@` id exits as for an unknown hub
  model. **Alternatives:** leave unpinned. **Why:** each mirrors the
  hub-model or pairing behavior already documented. **Files:**
  `verify/produced.py`, `cli/verify_cmd/`, `produced/walk.py`.
  **Reverse:** per item. — kept
- **Q:** Open points from the pass 6 tests. **Chose:** an unknown
  `--version` exits as for an unknown hub model, naming the existing
  versions; a version whose own record or recipe is damaged or newer is
  still removable whole; removing the highest version lets the next
  `admit` reuse that `N` (references also pin the recipe SHA-256).
  **Alternatives:** refuse damaged versions; never reuse `N` (needs
  extra state). **Why:** degraded hub models stay removable, and a
  reused `N` is never mistaken for the old version. **Files:**
  `remove/produced.py`. **Reverse:** per item. — kept
- **Q:** Review round 1 `[ask-user]` items. **Chose:** (1) a matching
  version with damaged outputs is not "already admitted": write a new
  version and name the damaged one; (2) identity for criterion 13
  compares recipe content without the input records' schema numbers and
  license text; (3) hash the local outputs in place before copying when
  a candidate matches; (4) refuse duplicate `--aux` base names; (5) an
  input version too new to read is exit 1; (6) one progress event per
  output copy and hash, as the plan promised; (7) strays under the `@`
  tree are drift in `verify`. **Alternatives:** (1) refuse at exit 5;
  (2) accept duplicates after record upgrades; (3) copy then match;
  (5) keep exit 2; (7) ignore strays (trusted archive). **Why:** never
  discard the owner's good bytes; the no-op exists so a retry never
  duplicates a large version; consistency with `pair` exit codes and
  the plan; a Finder copy of a version is an accident, not an attack.
  **Files:** `produced/`, `verify/produced*.py`, `docs/cli.md`.
  **Reverse:** per item. — kept
- **Q:** Review round 2 items. **Chose:** (1) the tool reference's
  schema stamp leaves the identity too; (2) `.DS_Store`, `Thumbs.db`,
  and `._*` names under the `@` tree are `note:` lines in `verify`, not
  drift; (3) every already-admitted or damaged-match result puts
  `verify --repo @NS/NAME` in `next`, since the identical check
  confirms the archived copy by existence and size only; (4) the admit
  interrupt text says the staging directory was removed and nothing was
  admitted; (5) live-staging detection gets dead-holder and other-host
  tests. **Alternatives:** (2) keep strict drift; (3) re-hash the
  archived copy on every identical retry (doubles the read).
  **Why:** the owner browses the archive's share from a Mac, and Finder
  writes metadata files there; a re-hash per retry costs as much as the
  admission. **Files:** `produced/recipe.py`, `verify/produced*.py`,
  `produced/walk.py`, `cli/admit_cmd.py`, docs. **Reverse:** per item. — kept
- **Q:** One agent for round 2's test-first and implementation.
  **Chose:** one agent, red shown before green. **Alternatives:**
  separate test-first and implementer agents. **Why:** five small,
  contained fixes; the independent check is the next review.
  **Files:** none. **Reverse:** n/a. — kept
