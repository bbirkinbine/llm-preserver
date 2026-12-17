# 0040 — Remove Runtime Views and `discover --match-ollama`

**Status:** shipped (PR #106)
**Last updated:** 2026-12-17

## Goal

Remove the two features that tie the tool to a runtime's own model
store: the `views` command (spec 0002, phase 1: a disposable
Ollama-shaped store of symlinks into the archive) and
`discover --match-ollama` (spec 0013: find the hub repo holding the
same bytes as a model in the local Ollama store).

Reason (Brian, 2026-12-17): each engine has its own requirements, and
the agent that builds a runtime can copy model files out of the archive
or link to them as that engine needs. Models are served from fast local
disk, so a symlink tree pointing at an archive on network storage is of
little use, and a per-runtime adapter is work the agent already does
better case by case. After this spec the tool's boundary is one
sentence: it archives, records, verifies, and proves a pairing loads;
it never arranges files for a runtime to serve.

Engine sources (`sources`), pairings (`pair add`), and the offline load
test (`pair test`) are unaffected. They record what an agent needs to
rebuild a runtime and are not runtime views.

This spec closes spec 0002 and replaces the TODO item that held the
number 0040 for "`views` for produced versions".

## Success criteria

1. **`views` is gone.** `llm-preserver views ...` exits with typer's
   unknown-command usage error, and `llm-preserver --help` does not
   list it. The `src/llm_preserver/views/` package and
   `cli/views_cmd.py` are deleted, with their tests. The
   `LLM_PRESERVER_VIEWS` environment variable, which only supplied the
   view destination, goes with the command.
2. **`discover --match-ollama` is gone.** The flag is rejected as an
   unknown option. `--search` and `--limit`, which exist only for match
   mode, are removed with it. Interactive `discover <name>` behaves
   exactly as before.
3. **`migrate --view-dest` is gone**, along with the preview's
   "refresh this view tree" lines and the stale-view note. The rest of
   the migrate preview is unchanged.
   The flag is removed outright, not kept as a deprecated no-op.
4. **The Ollama-name hint on `pull` stays, reduced.** A rejected repo
   id in Ollama's `hf.co/OWNER/REPO[:TAG]` form still gets the hint
   naming the equivalent `llm-preserver pull OWNER/REPO` command,
   since that translation needs no local store. A bare Ollama name
   (`name:tag`) gets the existing hint sentence without its
   `--match-ollama` clause; it already names `discover <name>`.
5. **No Ollama store reader remains.** `ollama_layout.py`,
   `ollama_store.py`, and `ollama_match.py` are deleted; what the
   criterion 4 hint needs moves to `ollama_name_hint.py`, which reads
   no store. `git grep -i ollama -- src` returns only that module, its
   one importer, and the existing comments in `hub/errors.py` and
   `pull_claim.py` that describe an Ollama-shaped id.
6. **Existing archives read unchanged.** No archive marker, record,
   manifest, `sources.json`, or `pairing.json` schema changes. A
   golden test builds one archive fixture (hub model, produced
   version, source, pairing) and asserts the stdout and exit codes of
   `status`, `show`, and `verify` against text captured from the tree
   before the removal. It passes on arrival and must still pass after.
7. **View trees already on disk are left alone.** They live outside
   the archive and hold only symlinks and a marker file; the tool
   never touched them after building and does not start now.
   `docs/cli.md` replaces its `views` section with a short
   "Removed in 0.6.0" section, which says that an existing view tree
   can be deleted by hand and that deleting it removes no archive
   bytes.
8. **Docs sweep.** `docs/ollama-hybrid.md` is deleted. The README
   loses the "Runtime views" bullet, the "Using with Ollama" section,
   and the doc link, and gains one sentence stating the boundary from
   the Goal. `docs/cli.md`, `docs/agents.md` (the safe-unattended
   table and the views link), `docs/data-structures.md` (the intro and
   the `VIEWS` diagram node), and docstrings in `archive_marker.py`
   and `layout.py` that list `views` among read-only commands are
   updated. `git grep -nIiE '\bviews\b|seed-store|match-ollama'`
   outside `docs/specs/`, `docs/adr/`, `docs/session-notes.md`, and
   TODO.md's `## Shipped` history returns nothing but the removal
   notes. The README line naming `ollama` as an optional runtime stays.
9. **Product spec and pointers.** `docs/specs/0000-product.md` drops
   `views` and `--match-ollama` from its "Not import" sentence, and
   its spec list marks 0002 as withdrawn by this spec. Spec 0002's
   status becomes `superseded-by-0040` (Brian, 2026-12-17). TODO.md drops the
   "0040 — `views` for produced versions" and "Runtime views, later
   phases" items, and the next-spec pointers move to 0041.
10. **Version 0.6.0.** A command group is removed, so MINOR bumps per
    the release scheme.

## Non-goals

- No replacement feature. The tool does not gain a "copy to local
  disk" or "stage for engine X" command; the agent does that with
  ordinary file tools.
- No change to `sources`, `pair add`, `pair test`, or `admit`.
- No archive format change and no `migrate` step.
- No cleanup of view trees on any host.
- Historical documents are not rewritten: shipped specs, ADRs, and
  `docs/session-notes.md` keep their references to `views` and
  `--match-ollama` as history.
- The README reframing for the public flip was a non-goal when this
  spec was approved. Brian asked for it on 2026-12-17, after the
  removal was done; see `## Docs simplification` below. It rides this
  branch as its own commit and changes no behavior.

## Notes

- **Size.** About 1,475 source lines across `views/`, `cli/views_cmd.py`,
  `cli/discover_match.py`, `ollama_layout.py`, and `ollama_store.py`,
  and about 20 test files that mention them. This is well past the
  five-file threshold, so the plan needs approval before any edit.
- **Test-first shape.** Most of the work is deletion. The new tests
  are the ones that pin what must survive: criteria 1 to 4 (the
  commands and flags are refused, the hint text), criterion 6 (archive
  reads unchanged), and the unchanged interactive `discover` path.
- **Tests that mention views in passing** (`test_cli_marker_gates.py`,
  `test_archive_schema.py`, `test_replace_readers_guards.py`, the
  migrate tests) need their `views` cases removed without dropping the
  other commands' coverage. The approved plan lists each one.
- **Open question:** `pair test` reads model files in place from the
  archive. Nothing here changes that; it is noted only because it is
  the one remaining place the tool hands archive paths to an engine.

## Approved implementation plan

**Approved:** 2026-12-17

Approved by Brian with the status word `superseded-by-0040` and every
planner assumption accepted. The planner's output, verbatim except
that its opening absolute path is dropped (public-repo hygiene). Its
gaps and assumptions are folded into the success criteria above; the
plan already assumed the chosen answers, so no re-plan was needed.

### Spec read-back

The spec removes two features that tie the tool to a runtime's own model store: the `views` command (an Ollama-shaped symlink store) and `discover --match-ollama` (with its `--search` and `--limit`), plus `migrate --view-dest` and its preview lines. A reduced Ollama-name hint on a rejected `pull` id survives, moved out of the store reader. No archive format changes; `status`, `show`, and `verify` read existing archives identically. Docs are swept, spec 0002 is closed, TODO pointers move to 0041, and the version becomes 0.6.0.

Gaps in the spec text:

- Gap: `withdrawn` status. The spec asks the plan to check the hooks. — **[DECISION NEEDED]** It is not a recognized status (details under Risks). This plan assumes `superseded-by-0040`.
- Gap: criterion 6 says "same output before and after", which one test cannot observe. — assumed: a golden test with expected text captured from the pre-removal tree.
- Gap: criterion 8's grep must return "nothing but the removal notes", but TODO.md's `## Shipped` entries for 0002 and 0013 (lines 677-696) name `views` and `--match-ollama`. The non-goals protect only specs, ADRs, and session notes. — assumed: `## Shipped` history stays, and the grep criterion is read as exempting it.
- Gap: `LLM_PRESERVER_VIEWS` (env var for `views --dest`) is never mentioned. — assumed: removed with the command, including its `docs/cli.md` rows.
- Gap: where the "removal note" lives in `docs/cli.md`. — assumed: a short "Removed in 0.6.0" section replacing the `## views` section.
- Gap: the new bare-name hint wording. — assumed: the existing sentence minus its `--match-ollama` clause (it already names `llm-preserver discover <model>`).

Where the code contradicts the spec:

- **`src/llm_preserver/ollama_match.py` is not named in the spec.** It serves only match mode and must go, with `tests/test_ollama_match.py`, or criterion 5's grep fails.
- **`refuse()` lives in `cli/discover_match.py`** and normal-mode `discover` uses it for its two "missing argument" refusals. It must move, not vanish.
- **Criterion 5's grep will still hit comments** in `hub/errors.py` (3) and `pull_claim.py` (1) describing the Ollama-shaped id. — assumed: these count as "the hint and its helpers" and stay.
- **`tests/test_cli_remove_produced.py` has no `views` reference** (only "preview"). No edit needed, despite the spec's note.
- The hint's bare-name branch calls `parse_ollama_name`, which pulls defaults from `ollama_layout.py`. The reduced hint needs only the model segment and the alphabet check, so no layout constant survives.

### Files to touch

Source, delete (11):
- `src/llm_preserver/views/` — `__init__.py`, `build.py`, `dest.py`, `ollama.py`, `sources.py`, `types.py`
- `src/llm_preserver/cli/views_cmd.py`
- `src/llm_preserver/cli/discover_match.py`
- `src/llm_preserver/ollama_layout.py`, `ollama_store.py`, `ollama_match.py`

Source, create (1):
- `src/llm_preserver/ollama_name_hint.py` — `ollama_shape_hint` plus the name-alphabet regex and `hf.co/` prefix; no store or layout code.

Source, edit (7):
- `cli/__init__.py` — drop the `views_cmd` import; fix the module docstring.
- `cli/discover_cmd/command.py` — drop `--match-ollama`, `--search`, `--limit` and the match branch; define `refuse` here; keep both positionals optional with their exit-2 messages.
- `cli/migrate_cmd/command.py` — drop `--view-dest` and `dests`.
- `cli/migrate_cmd/preview.py` — drop `STALE_VIEWS_NOTE`, `_echo_view_hints`, the `view_dests` parameter, and `shlex`.
- `cli/pull_exec/error_hints.py` — import the hint from the new module.
- `archive_marker.py` (line 184) and `layout.py` (lines 226-227) — drop `views` from the read-only command lists.

Tests, delete (12; test-first deletes each):
- `test_cli_views.py`, `test_cli_views_display.py`, `test_cli_views_env.py`
- `test_views_dest.py`, `test_views_ollama.py`, `test_views_sources.py`, `test_views_after_migrate.py`
- `test_cli_migrate_views_hint.py`
- `test_cli_discover_match.py`, `test_cli_discover_match_render.py`
- `test_ollama_match.py`, `test_ollama_store.py`

Tests, retarget (test-first edits):
- `test_ollama_shape_hint.py` — import from the new module; `test_name_tag_hint_points_match_ollama_at_the_full_name_tag` becomes "never names `--match-ollama`". This is the hint rule's one home.
- `test_cli_pull_ollama_shape.py` — the `pull` wiring test; the name:tag case asserts `discover <name>`.
- `test_cli_pull_claim_collisions.py` — line 131 asserts `--match-ollama`; change to the new hint text.
- `test_cli_discover_guards.py` — delete the match-mode tests (about lines 225-295); `test_limit_without_match_ollama_is_refused` moves to the new removal file.
- `test_cli_discover_max_rate.py` — delete the two match-mode tests and the `from test_cli_discover_match import ...` line.
- `test_cli_pull_progress_hints.py` — delete the match-mode `--progress` refusal test (line 221).
- `test_cli_marker_gates.py` — drop the `"views"` row (line 75) and the docstring mention; other commands keep their rows.
- `test_cli_migrate_gate.py` — delete the `views` test (line 160) and the docstring mention.
- `test_replace_readers_guards.py` — delete `test_views_never_picks_a_superseded_gguf`, its import (line 41), and the docstring clause.
- Comment-only: `test_archive_schema.py` (line 84), `test_cli_migrate.py` (line 10), `test_cli_pull_claim.py` (line 7).

Tests, create (2):
- `tests/test_cli_removed_surface.py` — `views` is an unknown command and absent from `--help`; `--match-ollama`, `--search`, `--limit` are unknown options on `discover`; `--view-dest` is an unknown option on `migrate`; the migrate preview has no stale-view or refresh lines. Unstyle output before asserting.
- `tests/test_cli_reads_golden.py` — criterion 6: one fixture archive (hub model, produced version, source, pairing, built from the existing `*_shapes.py` helpers); golden stdout and exit codes for `status`, `show`, `verify`. It passes on arrival; that is expected, not a missing red.

Docs and bookkeeping:
- `docs/ollama-hybrid.md` — delete.
- `docs/cli.md` — lines 25, 40, 51-54, 92, 206, 1500-1504, 3973, 3980; delete the `### discover --match-ollama` section (from 1510) and the `## views` section (from 4186); add the removal note with criterion 7's sentence.
- `README.md` — line 39 bullet, lines 133-155 section, lines 201-202 link; add the boundary sentence.
- `docs/agents.md` — lines 57, 81, 154, 160, 199.
- `docs/data-structures.md` — lines 6-7, 723, 870, and the `VIEWS` node at 1157 with its edges.
- `docs/specs/0000-product.md` — lines 95-99, 147-151, 213.
- `docs/specs/0002-runtime-views.md` — status line. `docs/specs/0040-remove-runtime-views.md` — status at close-out. `docs/specs/README.md` — regenerated by the hook.
- `TODO.md` — header at 218 to 0041; drop items at 230-246; check line 996; add the `## Shipped` entry.
- `AGENTS.md` — current-state block (lines 468, 477): 0040 shipped, 0002 status, next free number 0041.
- `docs/session-notes.md` — the 0040 entry.
- `pyproject.toml` `[project] version` to 0.6.0 and `uv.lock` via `uv lock`. The `[tool.uv]` section is not touched.

### Order of operations

1. Human resolves the status word, and approves the plan (well past the five-file threshold).
2. Capture golden `status` / `show` / `verify` output on the current tree for the criterion 6 fixture.
3. `/test-first`: create the two new files, retarget the listed tests, delete the 12 superseded files. Expected red: removal tests (commands and flags still exist) and the hint tests (`ModuleNotFoundError` for `ollama_name_hint`, old hint text).
4. Implement, CLI surface first: unregister `views`, strip the `discover` and `migrate` flags and preview lines. `test_cli_removed_surface.py` goes green.
5. Create `ollama_name_hint.py`, repoint `error_hints.py`. Hint tests go green.
6. Delete `views/`, `views_cmd.py`, `discover_match.py`, and the three `ollama_*` modules; fix the two docstrings.
7. Bump to 0.6.0 and relock.
8. Docs sweep, then run both spec greps (criteria 5 and 8) and `git grep ollama-hybrid`.
9. `/review-check`, plus `uv run mypy --platform linux src/`. Then `/review` and `/review-adversarial`.
10. Close-out on the branch: spec statuses, TODO `## Shipped`, session note, AGENTS block.

### Risks / open questions

- **[DECISION NEEDED] Status word for spec 0002.** `withdrawn (spec 0040)` is unknown to `.agentic/hooks/specs-status.sh`: it renders live rather than struck through, sorts as unknown, and is missing from the tally and from the vocabulary in `docs/specs/README.md` line 116. The close-out gate checks only the active spec, so it would not fail. Options: `superseded-by-0040` (recognized, struck through, no hook edit; assumed here), `abandoned` (recognized, but phase 1 did ship), or teach the managed hook `withdrawn` (adds the hook, the README vocabulary, and `tests/test_specs_status_hook.py` to the change). **Resolved 2026-12-17: `superseded-by-0040`.**
- `test_cli_migrate.py` line 188 asserts on the preview's final stdout line. Confirm it is not the stale-view note before removing that note.
- Shared helpers in `tests/conftest.py`, `tests/migrate_shapes.py`, and `tests/fake_hub.py` may be orphaned by the deletions. Check, and delete only the unused ones.
- The golden test partly duplicates existing `status` / `show` / `verify` suites. It is kept because criterion 6 asks for it by name; keep it to one fixture and three commands.
- README line 67 mentions `ollama` as a runtime someone may have. It is not a views reference; leave it unless the human wants all Ollama mentions gone.
- A `v0.6.0` tag and host upgrades are owed after merge. Tagging needs explicit approval. No archive format change, so hosts may upgrade in any order.

### Out of scope (won't touch)

- `sources`, `pair add`, `pair test`, `admit`, and every archive schema.
- Shipped specs other than 0002's status line, ADRs, and existing `docs/session-notes.md` entries.
- `.agentic/` hooks (unless the status decision picks the hook edit).
- View trees on any host, and the README reframing for the public flip.
- Any replacement "stage for engine" command.

## Unattended decisions

Brian asked for an unattended run on 2026-12-17 ("take your
recommendations"). Review findings tagged `[ask-user]` were decided
here; each is reversible. Both were reported to Brian, who then asked
for the commit and PR without changing either, so both are marked kept.

- **Q:** Should "Removed in 0.6.0" in `docs/cli.md` also warn that an
  existing view tree's links break once archive files move, and that
  an agent instruction block copied from an older `docs/agents.md`
  still names `--match-ollama`? **Chose:** yes, one sentence each.
  **Alternatives:** leave the section as criterion 7 worded it.
  **Why:** `migrate` no longer prints the stale-view note, so nothing
  else says it; both are facts an upgrading host hits. **Files:**
  `docs/cli.md`. **Reverse:** delete the two sentences. — kept
- **Q:** Carry the Ollama name-grammar citation into
  `ollama_name_hint.py`? **Chose:** yes, the existing citation from the
  removed `ollama_layout.py`, not a new retrieval. **Why:** the module
  still relies on that grammar; no new value was introduced, so the
  spec has no `## External references` section. **Files:**
  `src/llm_preserver/ollama_name_hint.py`. **Reverse:** drop the
  paragraph. — kept

## Review round (2026-12-17)

`/review` and `/review-adversarial` ran on the full working-tree change
set. The adversarial reviewer ran the old and new `ollama_shape_hint`
on 126,890 generated inputs with 0 differences beyond the removed
clause, and ran the golden test against the pre-removal tree (4
passed). Auto-fixes applied: the `discover` docstrings no longer name
the removed flag (criterion 5's grep), spec 0002's phase line, two
stale comments about the optional positionals, and the citation above.

Rejected-value search (test-first): `views`, `view_dest`, `view-dest`,
`seed_store`, `seed-store`, `match_ollama`, `match-ollama`,
`ollama_store`, `ollama_layout`, `ollama_match`, `discover_match`,
`LLM_PRESERVER_VIEWS`, `STALE_VIEWS_NOTE`. Kept matches in `tests/`:
the absence asserts in `test_cli_removed_surface.py` and the three
hint tests, and one docstring in `test_cli_reads_golden.py`.

## Docs simplification (Brian, 2026-12-17)

Asked for after the removal passed review: "simplify the README and
docs to better communicate our goals", easy for an AI agent to use and
simple for a human to understand. Docs only; no code or test changed.

- `README.md` rewritten: a personal tool run through an agent; what it
  does that a plain download does not (offline load test, pairings,
  lineage, hash checks); what it does not do; what an archive holds;
  install; a short walk-through; a command table. The host-upgrade
  list moved out to `docs/cli.md`.
- `docs/cli.md`: the opening is now a command table with links to each
  section, and a new "Upgrading hosts that share an archive" section
  holds the list moved from the README, unchanged.
- `docs/agents.md`: a five-line "In short" summary first, a section on
  using an archive from the engine's side, and links updated.

Checked: every relative link and anchor in the three files resolves
(script over heading slugs), and each command and flag the README
shows exists in `--help`.
