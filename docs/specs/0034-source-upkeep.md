# 0034 — Source upkeep

**Status:** shipped (PR #94)
**Last updated:** 2026-12-11
**Depends on:** 0031, 0033

Approved by Brian 2026-12-11; criterion 7 added at his request the same
day, before planning was approved.

## Goal

Fix four rough edges in engine-source archiving and pairings that the
first real use on the owner's archive (llama.cpp pinned at `b12322`, a
Qwen GGUF pairing recorded, 2026-12-11) and the spec 0033 review
turned up. None adds a command. A source that silently stops syncing is
the failure engine-source archiving exists to prevent, so the first
item matters most: today `status` shows the last successful sync and
never says a later one failed.

## Success criteria

1. **A failed sync is recorded.** When `sources sync` (not `--plan`)
   fails for a declared repo whose entry is well formed (a fetch
   failure, a stall, the repo-config check, a missing bare repo), the
   entry gets `last_sync_failure: {at, error, exit_code}`. `error` is
   the repo's error text as the envelope reports it, one line, at most
   500 characters. A later successful sync of that repo, or `add`
   re-fetching it, clears the field. The run's exit code and envelope
   are unchanged; if the failure cannot be written (the `sources.json`
   claim stays held), the repo reports it as `stamp_error`, as a failed
   success-stamp does today.
2. **`sources.json` moves to `schema_version` 2, `min_reader_version`
   1.** v2 adds the optional `last_sync_failure` field and the
   `min_reader_version` field itself. A v1 file loads as before; every
   save writes 2 and 1. Tools released before this spec know neither
   field and refuse a v2 file with the existing "newer than this tool,
   upgrade" message, so every machine that touches the archive upgrades
   once after this ships (criterion 7 is what makes it the last forced
   upgrade for additive changes).
3. **The failure is shown where sync state is shown.**
   - `status` engine section: a source whose failure is newer than its
     last success reads `sync failed <date>` in place of
     `synced <date>`.
   - `sources list`: the same in text; `last_sync_failure` (or null) in
     `--json`.
   - `show <source URL>`: a `last sync failed: <date>: <error>` line.
4. **Fetches keep their objects packed.** Every fetch the tool runs
   (`add`, `sync`, a pin's submodule fetch) passes
   `-c fetch.unpackLimit=1`, so a small fetch writes one pack instead
   of loose objects. No repo config changes, so the repo-config
   allowlist and existing repos are untouched. Existing loose objects
   are left where they are (6 on the owner's archive).
5. **`pair list` prints the note.** Text output gains a `  note: <note>`
   line after `launch:` when the pairing has a note, rendered the way
   the launch line is.
6. **`verify` checks pairings on an archive with no models and no
   `sources/`.** It no longer stops at "archive is empty" while
   `pairings/` holds pairings; it reports them (all pointing at missing
   files) and exits as the pairing checks decide.
7. **Forward-compatible reading of `sources.json` and `pairing.json`**
   (Brian, 2026-12-11), the archive marker's `min_reader_version` rule
   (spec 0031) applied to both files:
   - Each file may carry `min_reader_version`: the oldest schema a
     reader must understand to use the file correctly. Absent, it
     equals `schema_version`.
   - A file whose `schema_version` is newer than the tool but whose
     `min_reader_version` is not is **read**: fields the tool does not
     know are ignored, at every nesting level (entries, pins,
     references, files). Every read-only command works on it as on a
     current file: `status`, `show`, `sources list`, `pair list`,
     `verify`, and `remove`'s paired-file check.
   - Such a `sources.json` is **never written** by that tool: `sources
     add`, `sync`, `pin`, and `pair add` refuse at exit 1 with the
     existing upgrade message, before any fetch or write, because a
     rewrite would drop the fields it does not know. `pairing.json` is
     never rewritten by any tool, so it needs no write rule.
   - A file whose `min_reader_version` is newer than the tool is
     refused or reported as newer exactly as a newer file is today.
   - The rule for writers, recorded in `docs/data-structures.md` and as
     an amendment note on ADR 0004 rule 12: an additive change keeps
     `min_reader_version`; raise it to the new `schema_version` when a
     reader that ignores the new fields would act wrongly (a field that
     adds references to model files or commits, or changes what an
     existing field means).
   - `pairing.json` keeps `schema_version` 1 in this spec and gains no
     fields; only its reader changes, so a later additive pairing
     change can ship without forcing an upgrade.

## Non-goals

- Consolidating packs. Each fetch that brings objects adds one pack;
  merging them (`git repack -a -d --keep-unreachable` or
  `--geometric`) is a later item, only if pack count proves to matter.
- Repacking existing loose objects.
- Recording failures of `add` or `pin` (they leave no stale "synced"
  date behind: `add` fails before declaring, `pin` reports in its own
  run).
- Scheduling syncs; cron stays the user's (docs/cli.md has the line).
- The EXL3 pairing on the owner's archive and `pair test` (spec 0035).
- Changing `model-record.json` or the archive marker: the record is
  already flagged-not-refused, and the marker already has
  `min_reader_version`.
- Teaching tools released before this spec anything: they cannot
  learn the new rule, so they upgrade once.

## Notes

- `sources/sync.py` is at 275 lines; recording the failure moves the
  stamp helpers into their own module to stay under 300.
- `fetch.unpackLimit`: git-fetch(1) / git-config(1) at
  https://git-scm.com/docs/git-config (retrieve and pin in the code
  comment at implement time, per the provenance rule).

## Planning decisions (approved by Brian 2026-12-11)

Answers to the gaps the planner's read-back found; the criteria above
are read with these.

- **"Well formed" (criterion 1):** a failure is recorded only after the
  entry passes its layout-path, URL-match, and real-directory checks.
  Recorded: a missing bare repo, the repo-config check, and fetch
  errors or timeouts (exit 3, 4, 5). *(Revised after review, Brian
  2026-12-11: a held repo claim is not recorded. It says nothing about
  the upstream, and recording it raced a concurrent run's success,
  leaving `sync failed` on a freshly synced repo.)* A hand-edited or
  tampered entry is refused at exit 1 as today and records nothing.
- **Error text:** `SyncedRepo.error` with userinfo redacted, whitespace
  (U+2028/U+2029 included) collapsed to single spaces, cut to 500
  characters ending in `...` when cut. Loading does not enforce the cap.
- **A failure that cannot be recorded** keeps the failure's own exit
  code and sets a new `record_error` field; `sync` text prints
  `  the failure was not recorded: <record_error>` (D5). *(Revised
  after review, Brian 2026-12-11: the plan reused `stamp_error`, which
  would have given that field a second meaning; `stamp_error` keeps
  "fetch succeeded, time not written" only. An added field keeps
  `sources.sync/1` under ADR 0005.)*
- **`pair add` never matches a pairing a newer tool wrote** as
  "already recorded" (Brian 2026-12-11, after review): it may differ
  in fields this tool cannot see. A near-duplicate in its own dated
  directory loses nothing.
- **What clears a failure:** a successful sync, `add` re-fetching, and
  a pin's successful submodule fetch of that repo (shared
  `record_fetched`, D4).
- **Text forms:** `sources list` appends `  sync failed: <at>` when the
  failure is newer than the last success; `show <url>` prints
  `last sync failed: <date>: <error>` whenever the field is set;
  `verify` on a pairings-only archive prints `no models (pairings
  only)`.
- **Forward compatibility (criterion 7):** unknown fields are ignored
  with pydantic's per-call `extra="ignore"` on the newer-readable path
  only, with a `ForwardReadable` mixin as the fallback if nested models
  are not covered (D1). `load_sources` stays strict for writers; a new
  lenient `read_sources` serves read-only callers (D2). A newer-readable
  file that still fails validation, or a malformed `min_reader_version`,
  is reported as newer, never corrupt (D3). `sync --plan` refuses a
  newer `sources.json` like a real sync. `pairing.json`'s loader drops a
  `min_reader_version` key before validation; it is not a model field.
- **Version:** pyproject stays `0.2.0`; `v0.2.0` is untagged, so no
  released tool ever wrote a v1 `sources.json`. Tagging stays Brian's.
- **`pair test` is spec 0035;** next-spec pointers move on this branch.

## Approved implementation plan

**Approved:** 2026-12-11

### Spec read-back
I wrote this section from the spec alone. The spec makes `sources sync` record a failed sync on the repo's `sources.json` entry, and makes `status`, `sources list` and `show <url>` show that failure. To hold the new field, `sources.json` moves to schema 2 with `min_reader_version` 1. Every fetch keeps its objects in a pack. `pair list` prints the note. `verify` checks pairings even when the archive has no models and no `sources/`. Both `sources.json` and `pairing.json` get the archive marker's `min_reader_version` rule: a tool reads a newer file it can still understand and ignores unknown fields, but never rewrites such a `sources.json`. (Gaps and their answers are in "Planning decisions" above.)

Where the spec conflicts with the code (each is handled in this plan):
- `save_sources` dumps whatever `schema_version` it loaded (`store.py:154`), so it must write the current versions instead.
- `PairingFile._consistent` rejects any `schema_version != 1` (`pairings/models.py:95`). That blocks reading a schema-2 pairing, so it must accept `>= 1` and leave the gating to the loader.
- Writers already refuse a newer file, because `load_sources` is strict and every writer calls it: `add.py:104`, `sync.py:143`, `pin.py:127`, `pin_walk.py:213`, `pairings/add.py:90`, and `update_sources`. The real work in criterion 7 is a new lenient read path.
- `SOURCES_SCHEMA_VERSION` is also written as `Reference.target_schema_version` (`pin_walk.py:184`, `pairings/add.py:176`). New commit refs will carry 2 and old ones keep 1, which is intended. `tests/test_pairings_add.py:79` pins the literal 1.
- A pin's submodule fetch also calls `record_fetched` (`pin_walk.py:278`), so the same code stamps `last_synced_at` for `add` and for pins.

### Files to touch

**Source**
- `src/llm_preserver/file_versions.py` (new, ~60): `reader_verdict(loaded, tool_version) -> "current" | "readable" | "newer"`. Non-int `schema_version` → current (validation then reports it invalid); schema ≤ tool → current; schema > tool → read `min_reader_version` (absent = schema; non-int, below 1, or above schema → newer; ≤ tool → readable; otherwise newer). Mirrors `archive_marker.marker_versions`; `archive_marker.py` unchanged.
- `sources/models.py` (105): `SOURCES_SCHEMA_VERSION = 2`, `SOURCES_MIN_READER_VERSION = 1`; `SyncFailure{at, error, exit_code}`; `SourceEntry.last_sync_failure: SyncFailure | None`; `SourcesFile.min_reader_version` (after `schema_version`); `SourceEntry.failed_since_success() -> SyncFailure | None` comparing datetimes.
- `sources/store.py` (210): shared raw read; `load_sources` (strict) refuses anything but `current` with the existing upgrade message; `read_sources` validates leniently on `readable`, refuses on `newer`; `save_sources` writes 2 and 1 and refuses a model whose `schema_version` is above the tool's as a backstop (~255).
- `sources/sync_record.py` (new, ~80): `_record_sync` and `_stamp` moved from `sync.py`, plus `record_sync_failure` and `failure_text`.
- `sources/sync.py` (275): `_sync_one` calls `record_sync_failure` on recordable failures, outside `--plan`, keeping the failure's exit code.
- `sources/add.py` (235): `record_fetched` clears `last_sync_failure`.
- `sources/refs.py` (294): `fetch_repo` adds `KEEP_PACKED = ("-c", "fetch.unpackLimit=1")` with an in-session git-config(1) provenance comment; `follow_default_branch`, `_symref_target`, `_is_plain_branch` move out (~240 left).
- `sources/default_head.py` (new, ~75): the moved default-branch code.
- `sources/listing.py` (179): `read_sources`; `ListedSource.last_sync_failure` (dict with `at` in Z form, or None) and `sync_failed_at`.
- `cli/sources_cmd/list_cmd.py` (67): the `sync failed:` text.
- `cli/sources_cmd/sync.py` (82): the unrecorded-failure line.
- `cli/status_sources.py` (184): `sync failed <date>` in place of `synced <date>`; docstring 0034 → 0035.
- `cli/show_source.py` (126): `read_sources`; `last sync failed: <date>: <error>` after `last synced:`.
- `verify/sources.py` (245): `read_sources`.
- `verify/pairings.py` (236): `read_sources`; docstring 0034 → 0035.
- `pairings/index.py` (232): `_declared_sources` uses `read_sources`; docstrings say "newer" means "needs a newer reader".
- `pairings/models.py` (162): `load_pairing` goes through `reader_verdict`; readable → lenient validate; `min_reader_version` key dropped before validation; `_consistent` accepts `schema_version >= 1`; `PairingNewerError` only on `newer`.
- `cli/pair_cmd/list_cmd.py` (123): `  note: <note>` after `launch:`; docstring 0034 → 0035.
- `cli/verify_cmd/command.py` (191): empty-archive return also requires `not has_pairings(path)`; pairings-only summary line.
- Not touched: `pin.py`, `pin_walk.py`, `pairings/add.py`, `remove/pairing_guard.py` (benefits through `load_pairing`), `archive_marker.py`.

**Tests retargeted or edited (nothing deleted)**
- `tests/test_cli_sources_sync_list.py:200`: monkeypatch → `llm_preserver.sources.sync_record.update_sources`.
- `tests/test_sources_default_head.py:108`: import `_symref_target` from `sources.default_head`.
- `tests/sources_shapes.py::corrupt_a_blob`: move the pack and idx out, `git unpack-objects < pack` into the repo, then corrupt the loose blob; plus a `newer_readable_sources(root)` helper (schema 3, `min_reader_version` 2, unknown keys at every level).
- `tests/pairing_shapes.py`: `newer_readable_pairing` helper (schema 2, `min_reader_version` 1, unknown keys at every level).
- `tests/test_sources_add.py:79`: `(2, 1)` for `schema_version`, `min_reader_version`.
- `tests/test_pairings_add.py:79`: literal 1 → `SOURCES_SCHEMA_VERSION`.
- `tests/test_sources_store.py:37-61`: parametrize the newer test over `load_sources` and `read_sources`.
- `tests/test_sources_list.py`: key assertion includes `last_sync_failure: None`.
- Existing refuse-newer pairing tests stay and pin "refused exactly as today": `test_pairings_index.py:169`, `test_remove_pairings.py:131`, `test_cli_verify_pairings.py:100`, `test_verify_pairings.py:103`, `test_cli_show_pairing_marks.py:133`, `test_cli_status_pairing_marks.py:168`, `test_pairings_model.py:144`.
- Docstrings 0034 → 0035: `tests/test_cli_status_pairings.py:6`, `tests/test_verify_pairings.py:7`.

**Docs**
- `docs/cli.md`: sources sync (~1642: failure record, what clears it, one-time upgrade); sources list (~1750, sample ~1768: text and JSON field); "Pairing marks and engine sources" (~2273: `sync failed`; 2282 0034 → 0035; 2286 `newer pairing` means needs a newer reader); show (~2347: new line); pair list (~2112: `note:` sample; 2128 0034 → 0035); verify → Pairings (~2500, 2543: pairings-only archive; "newer" means `min_reader_version`).
- `docs/data-structures.md`: `sources.json` example and table (278–322: schema 2, `min_reader_version`, `last_sync_failure`); reference examples 299, 428, 436 → 2; `pairing.json` row (463): `min_reader_version`; 408, 477: 0034 → 0035; version table (490–494): reword Sources file and Pairing file rows and add the writer-rule paragraph.
- `docs/adr/0004-engine-source-preservation.md`: amendment note dated 2026-12-11 under rule 12's first bullet.
- `TODO.md`: line 194 header → 0035; smaller items 720, 724, 742 → Shipped at close-out (724 reworded: fetch-time flag, not repo config).
- `AGENTS.md`: next free spec number → 0035 now; 0034 shipped (PR #N) at close-out.
- Close-out: `docs/session-notes.md`, spec status flip, `docs/specs/README.md`.
- History left alone: "spec 0034" mentions in shipped specs 0031 and 0033.

**Migrations and versions:** `sources.json` 1 → 2 on first save; no `migrate` step; no change to the archive marker, `model-record.json`, or `pairing.json`.

### Order of operations
Each slice is test-first, then implementation, then a focused pytest run.
0. Human approves the plan (~35 files).
1. Slice 1, criteria 1 and 2 up to `sources list --json`: models, v2 save, `sync_record.py`, `_sync_one` hook, clearing in `record_fetched`, `ListedSource.to_dict`; retarget the monkeypatch. Check: a sync against a removed upstream, then `sources list --json` shows `last_sync_failure`.
2. Slice 2, rest of criterion 3: `failed_since_success`, `status` cell, `sources list` text, `show` line.
3. Slice 3, criterion 7: `file_versions.py`, `read_sources` + strict `load_sources`, `load_pairing`, switch the five readers, relax `_consistent`. Check D1 first; switch to the mixin if nested tests fail.
4. Slice 4, criterion 4: split `refs.py` into `default_head.py` (retarget test import), `KEEP_PACKED`, fix `corrupt_a_blob`.
5. Slice 5, criterion 5: `pair list` note.
6. Slice 6, criterion 6: `verify` pairings-only archive.
7. Docs sweep; grep `docs/ README.md TODO.md src/ tests/` for `0034`, `schema_version": 1`, `unpackLimit`, `archive is empty`.
8. `/review-check` (+ `uv run mypy --platform linux src/`), then `/review` and `/review-adversarial`.
9. Live check on the owner's archive: a sync with the network off records the failure; `git count-objects -v` shows 0 new loose objects after a sync; `pair list` shows the note.
10. Close-out commit on the PR.

### Tests to write first
- `tests/test_file_versions.py` (new): T1 verdict table (current, readable, newer; absent `min_reader_version`; malformed → newer; non-int schema → current).
- `tests/test_sources_store_versions.py` (new): T2 `read_sources` reads a newer-readable file, dropping unknown keys at top level, entries, pins, submodule refs, unresolved links, `last_sync_failure`; T3 `load_sources` refuses it at exit 1 with "newer … upgrade"; T4 a v1 file loads and saves as 2/1; T5 `save_sources` refuses a model newer than the tool; T6 a readable file that fails validation is reported newer, not invalid; plus `failed_since_success` (newer, older, no success).
- `tests/test_pairings_model.py` (edit): T7 a newer-readable pairing loads, dropping unknown keys at top level, engine, depends, files, ref; `min_reader_version: 99` → `PairingNewerError`; schema 1 with `min_reader_version: 1` loads.
- `tests/test_sources_sync_failures.py` (new): parametrized over upstream removed, missing bare repo, repo-config check, stall (`fetch_repo` raises `SourceEnvError`), each recording `{at, error == SyncedRepo.error, exit_code}`; one line ≤ 500 chars incl. U+2028; malformed entry or `--plan` records nothing; later sync clears; `add` after deleting the bare repo clears; unwritable failure → `stamp_error`, failure's exit code, bytes unchanged.
- Criterion 3 wiring: `status` `sync failed <date>`; `sources list` text and `--json`; `show` `last sync failed:` line.
- `tests/test_sources_packing.py` (new): `fetch_repo` leaves 0 loose objects, writes a pack, adds no `fetch.unpackLimit` key to repo config; wiring parametrized over `add`, `sync`, a pin's submodule fetch.
- `tests/test_forward_compat_readers.py` (new): `status` (engine section; pairing mark shows the id, not `newer pairing`), `show <url>`, `show <model>`, `sources list`, `pair list` (`recorded`), `verify` (both sections, exit 0), `remove` (unreferenced file proceeds; a file the newer-readable pairing references is refused, named).
- `tests/test_forward_compat_writers.py` (new): parametrized over `sources add`, `sync`, `sync --plan`, `pin`, `pair add`: exit 1 with the upgrade message; `sources.json`, refs, `pairings/` byte-identical.
- `tests/test_cli_pair.py`: `note:` after `launch:`, absent without a note, multi-line note on one line.
- `tests/test_cli_verify_pairings.py`: no models, no `sources/`, one pairing → reported with files missing, exit 5.

### Risks / open questions
- D1 is unverified until T2/T7 run; mixin fallback.
- `pair add`'s `find_identical` will match a newer-readable pairing equal on known fields and answer "already recorded"; acceptable under the writer rule, but a behavior change.
- git's stderr (untrusted) lands in archive data; redacted and collapsed to one line.
- First save makes `sources.json` v2; pre-0034 builds elsewhere then refuse the `sources` commands.
- `sources list --json` keeps `llm-preserver.sources.list/1` while gaining a field; confirm ADR 0005 treats an added field as non-breaking.
- `refs.py` split: one test import changes.

### Out of scope
- Pack consolidation, repacking existing loose objects, repo-config changes.
- Recording `add` or `pin` failures; scheduling syncs.
- `pair test` / `proven` (spec 0035); the EXL3 pairing.
- `model-record.json`, the archive marker, `archive_marker.py`.
- Any change for tools released before this spec.
- A general fix for `clean_text`'s U+2028 gap.
- Editing history in shipped specs 0031 and 0033.
