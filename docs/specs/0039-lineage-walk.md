# 0039 — Lineage Walk in `show`

**Status:** shipped (PR #103)
**Last updated:** 2026-12-13
**Depends on:** 0036, 0037, 0038

## Goal

ADR 0006 rule 5: "Because inputs may themselves be produced, the
recipes form a graph from hub-verified roots to the artifact in use.
`show` walks it. A produced artifact whose inputs are all archived and
verified has an unbroken chain back to hub hashes." Today
`show @NAMESPACE/NAME` lists each version's direct inputs only, and the
only trace of a grandparent is a license entry marked `via` the
immediate produced input. This spec adds the walk: under each readable
version, `show` prints a `lineage:` tree that follows every produced
input through its own recipe until each branch ends at a hub model
file (a root), and ends with a one-line verdict saying whether the
chain is unbroken back to hub hashes.

The walk is read-only, deterministic, and cheap: it re-uses the
per-input checks `verify` already makes for one hop (record entry,
file present at its recorded size, pins equal to what is archived,
and the small `recipe.json` re-hashed against its version's record),
and never hashes a model file. "Verified" in the verdict therefore
means what ADR 0006 can promise from records: each step archived and
pinned consistently, and each root file recorded with provenance
`verified` (its SHA-256 matched a hub-declared hash at pull time). The
full byte check stays `verify --repo`, and the verdict says so.

No schema or archive change: recipes already pin every input by file
SHA-256 and every produced input by its version's recipe SHA-256.

Also on this branch: the README's upgrade lines for 0.5.0 move to
0.5.1 (owed from the 0.5.1 fix, PR #102).

## Success criteria

1. **The tree.** For each readable version, `show @NS/NAME` prints a
   `lineage:` block after the version's existing recipe lines and
   before `files:`. Its first line names the version (`@NS/NAME vN`);
   each input is one indented line under the node whose recipe names
   it, one level deeper per hop, in recipe input order:
   - a produced input prints `@NS2/NAME2 vM  <path>` and then its own
     inputs beneath it;
   - a hub input prints `owner/repo  <path>` and its root state
     (criterion 3), and has no children.
   Several inputs from one version each get a line; the version's
   subtree is printed under the first and not repeated (criterion 5).
   Layout: `  lineage:`, then `    @NS/NAME vN`, then two more spaces
   per hop; `problem:`, `not checked:` and `note:` lines sit two spaces
   deeper than the input they describe; the verdict and its caveat sit
   at two spaces. The shown version gets the same version-level checks
   as a produced input (its record readable, its `recipe.json` hashing
   to the SHA-256 its record holds); a failure prints `problem:` under
   its line, counts toward P, and the walk does not go below it, since
   its inputs come from that unchecked recipe. The shown version's own
   output files are not part of the walk: the `files:` block lists
   them and `verify --repo` checks them.
2. **Each step is checked as `verify` checks one hop.** A hub input is
   checked against its model record (archived, file in the record,
   recorded SHA-256 equal to the pin, present on disk at its recorded
   size; a replaced file whose superseded copy holds the pinned bytes
   is fine and noted). A produced input is checked as `verify` checks
   it (id and version archived with that spelling, file in that
   version's record at the pinned SHA-256 and recorded size, the
   version's `recipe.json` matching its record's recipe SHA-256, and
   that SHA-256 equal to the `produced` pin). A failed check prints
   `problem: <text>` indented under that input's line, in the same
   words `verify` uses without its `input <target>:` prefix (the line
   above names the input), and the walk does not descend below a
   produced input whose check failed. A step whose directory cannot be
   listed or read (`OSError`, e.g. a share that drops mid-walk) is a
   `problem: cannot read ...` on that step, never a crash. An input
   whose target does not
   parse in the form its kind needs (only a hand-edited or newer
   recipe can hold one) is a problem, never a crash: a produced input
   prints `verify`'s `an input from a produced version is
   @NAMESPACE/NAME/v<N>/PATH`, a hub input the parse error. A replaced
   root whose superseded
   copy holds the pinned bytes prints `note: was replaced; the pinned
   bytes are kept as superseded copy <path>` (verify's note without its
   `input <target>` prefix).
   Version-level results (record, recipe re-hash, recipe parse) are
   computed once per version per invocation; edge-level checks (file
   in record, size on disk, both pins) run on every edge.
3. **Roots say what is known.** A hub input whose file entry has
   provenance `verified` prints `hub-verified`; any other provenance
   prints `not hub-verified (<provenance>)`, e.g.
   `not hub-verified (hashed-locally)`; a file entry with no recorded
   provenance (older records) prints `not hub-verified (unknown)`. A
   replaced root takes the provenance of the superseded entry that
   holds the pinned bytes. A hub input whose check failed prints its
   problem instead. A hub record reads exactly as `verify` reads it
   (an unparseable one is a problem; one with a higher
   `record_schema_version` that still loads is read, as `verify` does),
   never as "not checked". The state follows the path after two spaces:
   `owner/repo  <path>  hub-verified`.
4. **Newer and unreadable steps stop the branch, loudly.** A produced
   input whose version (record or recipe) needs a newer reader prints
   `not checked: its version needs a newer reader` and is not
   descended; an unreadable input recipe prints its read error as a
   problem. Neither aborts the rest of the walk or the rest of `show`.
5. **Diamonds and cycles terminate.** A produced version reached a
   second time anywhere in one version's tree (by another path, or by a
   second file of the same version) prints its line with
   `(see above)` and is not expanded again; its checks still run for
   that edge. `(see above)` is used only for a version expanded earlier
   in the same tree; a version that was reached earlier but not
   expanded (it failed, or needs a newer reader) prints its own result
   again. A version reached again while it is still being expanded
   (only possible through a hand-edited recipe) prints
   `problem: cycle: <@NS/NAME vN> is already on this path` and is not
   expanded; the edge's own checks still run, and since hash pins make
   a consistent cycle impossible, a pin problem prints with it. Every
   walk terminates.
6. **The verdict.** The block ends with one line:
   - `lineage: unbroken back to hub hashes (N step(s), R hub root(s))`
     when every step passed, nothing was left unchecked, and every root
     is hub-verified;
   - `lineage: complete, but K root file(s) are not hub-verified` when
     every step passed and nothing was left unchecked but some root is
     not `verified`;
   - `lineage: not fully checked (U step(s) need a newer reader)` when
     nothing failed but something was left unchecked;
   - `lineage: broken (P problem(s))` when any check failed (this wins
     over the others).
   Each verdict line is followed by
   `(checked from records and sizes; run verify --repo on each id above to re-hash)`
   so the line never claims more than was checked: `verify --repo` on
   the shown id alone re-hashes only its own files, not its ancestors'
   or the hub roots'.
   Counts: N is every printed input edge, `(see above)` edges
   included; R and K count distinct `owner/repo/<path>` root targets;
   U counts `not checked` lines; P counts `problem:` lines.
7. **Exit code unchanged.** `show` still exits 0 for an admitted id,
   whatever the walk finds: it reports, `verify` judges. The existing
   exit-1 refusals (malformed or unknown id) are unchanged.
8. **Read-only and bounded.** The walk writes nothing, takes no lock,
   hashes no model or aux file (only each walked version's
   `recipe.json`, as `verify` does), and checks each produced version
   once per `show` invocation (memoized), so a long or wide chain costs
   one recipe read per distinct version.
9. **Output is scrubbed.** Every printed id, path, and problem passes
   through `clean_text(single_line=True)` as the rest of `show` does.
10. **Docs.** `docs/cli.md`'s `show` section describes the `lineage:`
    block, the verdicts, and that it does not re-hash; the "walking
    the whole lineage is spec 0039's" sentence is replaced.
    `docs/data-structures.md`'s produced-artifacts section points at
    the walk. The README's 0.5.0 upgrade lines say 0.5.1 where the
    stored-aux layout matters (the recipe-schema-2 fact about 0.5.0
    stays). TODO's 0039 entry moves to Shipped at close-out.
11. **Version 0.5.2.** `pyproject.toml` and `uv.lock` say 0.5.2, so a
    host's installed version shows whether it has the walk.

## Non-goals

- `show --json` (TODO; `show` has no JSON form today).
- Re-hashing files during the walk; `verify --repo` stays the byte
  check.
- A lineage walk in `verify` or `status` (verify already checks each
  version's direct inputs; walking from every version would check each
  edge many times).
- Record lineage fields (`parent_models`, ADR 0002 / spec 0016); the
  walk reads recipes.
- Walking hub `base_model` metadata past a hub root (spec 0017's
  grouping stays separate).
- A reverse walk ("what was made from this") in `show`.
- `views` for produced versions (spec 0040).

## Notes

- Existing `src/llm_preserver/lineage.py` is spec 0017's hub grouping;
  the new module needs another name.
- `via` on licenses names only the immediate produced input; the walk
  is the only place the full path shows.
- Cycles cannot be made through `admit` (inputs must already exist and
  a `produced` pin is the input's recipe hash), so criterion 5's cycle
  case is a guard against hand edits.

## Approved implementation plan

Approved 2026-12-13 under the owner's standing "run unattended"
instruction (see `## Unattended decisions`). The planner's output,
verbatim except that its closing absolute paths are made
repo-relative (public-repo hygiene). Its gaps and assumptions are
folded into the success criteria above.

### Files to touch

**New (src)**
- `src/llm_preserver/produced/chain_nodes.py` (~70): `LineageNode`
  (kind hub/produced, home, path, problems, notes, root state, newer,
  see_above, cycle, children) and `LineageTally` (steps, roots set,
  unverified roots set, unchecked, problems) dataclasses; no I/O.
- `src/llm_preserver/produced/chain_walk.py` (~190): `LineageWalker(root)`
  built once per `show`; one `RecordBook`, a version memo keyed by
  `@NS/NAME/vN`, `walk(entry: IndexedVersion) -> (LineageNode, LineageTally)`.
  DFS with an on-path stack (cycles) and an expanded-in-this-tree set
  (`(see above)`). Hub edge: `verify.pairings.file_problem(ref, book,
  pinned_by="the recipe")`, root state from the entry's `provenance`.
  Produced edge: memoized `check_version`, then `find_file_entry` +
  `check_entry_on_disk` + `pin_problems`; `InputVersionNewerError` marks
  the edge newer. Importing from `verify` has precedent
  (`produced/match.py`).
- `src/llm_preserver/cli/show_lineage.py` (~90): `lineage_lines(node,
  tally)` and `verdict_lines(tally)` (precedence broken > not fully
  checked > complete-but > unbroken, plus the caveat line).

**Edited (src)**
- `src/llm_preserver/produced/chain_inputs.py` (190 → ~235): public
  `check_version(root, home, name, findings) -> CheckedVersion | None`
  (vdir, record, recipe, recipe_sha256) composed from the existing
  private helpers; raises `InputVersionNewerError`.
  `check_produced_input` unchanged (its problem order sets admit's exit
  codes).
- `src/llm_preserver/verify/produced_refs.py` (91 → ~105): move the two
  pin-mismatch strings into an unprefixed `pin_problems(...)`;
  `check_produced_ref` prefixes them, so `verify` output is unchanged.
- `src/llm_preserver/cli/show_produced.py` (140 → ~152): one
  `LineageWalker` per `show`; insert `lineage_lines(...)` between the
  recipe lines and `files:`; scrubbing comes from the existing loop.

**Tests**
- `tests/lineage_shapes.py` (new, ~120; `produced_shapes.py` is at 293):
  `chain(arch, tmp_path)`, `set_hub_provenance(root, path, value)`,
  `plant_cycle(...)`.
- `tests/test_produced_chain_walk.py` (new, ~250): tree shape and input
  order; hub problems (model missing, path not in record, pin mismatch,
  wrong size); replaced-root note; root states verified /
  hashed-locally / None; produced problems with no children (id
  missing, version missing, file not in record, recipe bytes tampered,
  pin mismatch); newer record and newer recipe give not checked;
  unreadable input recipe gives a problem.
- `tests/test_produced_chain_walk_bounds.py` (new, ~180): diamond by
  second path and by second file (edge checks still run); cycle
  terminates with its problem; memo spy (one `check_version` call per
  distinct version across v1 and v2); read-only (archive snapshot
  equal, `hashing.sha256_of` never called); tally counts.
- `tests/test_cli_show_lineage.py` (new, ~130): `verdict_lines` over the
  four verdicts plus precedence, caveat always follows; `show` wiring
  (exact block between recipe lines and `files:` for a two-hop chain);
  a broken chain still exits 0; an unreadable or newer shown version
  prints no block. `click.unstyle`; no counting through
  `combined_output`.
- No existing tests superseded; verify/admit wording tests stay green.

**Docs and close-out**: `docs/cli.md` show section; `docs/data-structures.md`
produced-artifacts paragraph; `README.md` 0.5.1 wording; `TODO.md`
(0039 to Shipped, next spec 0040); `AGENTS.md` current state;
`docs/session-notes.md`; spec status flip; dashboard regenerated.

### Order of operations (gate green at each)

1. Pass 1 — one hop, hub inputs, visible in `show`: wiring test
   (single-hop default version), `verdict_lines`, walk-level hub checks,
   replaced note, root states. Implement `chain_nodes.py`,
   `chain_walk.py` (hub edges only), `show_lineage.py`, wiring.
2. Pass 2 — produced inputs and descent: produced-edge problems, newer,
   unreadable recipe, two-hop tree and two-hop `show` block. Implement
   `check_version`, `pin_problems`, produced edges and descent.
3. Pass 3 — diamonds, cycles, bounds: see-above (both kinds), cycle,
   memo spy, read-only/no-hash, tally counts. Implement the on-path
   stack, expanded set, memo sharing.
4. Docs sweep and close-out (grep `0039`, `direct inputs`, `0.5.0`;
   `closeout-check.sh`).

### Risks

- More than 5 files (about 6 src, 4 tests, 7 docs).
- Version bump (decided: 0.5.2, criterion 11).
- `check_produced_input` stays as is; the version-level sequence is
  composed twice from shared private helpers (reorder would change
  admit's exit codes).
- A cycle line always comes with a pin problem; the cycle test needs a
  two-recipe hand edit.
- A hub root whose record needs a newer reader reads as a problem, as
  in `verify`.
- `produced_ids(root)` scans once per distinct version (memo-bounded);
  `RecordBook` reads each hub model once.
- Problem details carry absolute archive paths; tests assert on
  substrings.

### Out of scope

`show --json`; a walk in `verify`/`status`; a reverse walk; record
lineage fields (0016); walking hub `base_model`; `views` for produced
ids (0040); `show` for hub ids; `verify` output and exit codes; admit
and pair check order and wording; re-hashing; any archive write, lock,
or schema change.

## Unattended decisions

- **Q:** Version bump for a read-only `show` addition. **Chose:** 0.5.2.
  **Alternatives:** no bump; 0.6.0. **Why:** no format or command-group
  change (so not MINOR), but a bump lets `uv tool list` on each host
  show whether it has the walk. **Files:** `pyproject.toml`, `uv.lock`.
  **Reverse:** drop the bump. — kept
- **Q:** Exit code when the walk finds problems. **Chose:** unchanged
  (0). **Alternatives:** exit 5 like `verify`. **Why:** `show` reports;
  `verify` judges, and an agent branching on `show`'s exit would treat
  a display command as a check. **Files:** `cli/show_produced.py`.
  **Reverse:** return the verdict's exit from `show`. — kept
- **Q:** What "verified" means in the verdict. **Chose:** records,
  sizes, pins and recipe re-hash per step; roots `hub-verified` only
  for provenance `verified`; a caveat line on every verdict pointing at
  `verify --repo`. **Alternatives:** re-hash during `show`; trust
  without checking. **Why:** ADR 0006 rule 5 asks for "archived and
  verified" while `show` must stay cheap; the caveat keeps the label to
  what was checked (labels-say-what-is-known). **Files:**
  `cli/show_lineage.py`. **Reverse:** add a `--rehash` flag later. — kept
- **Q:** Problem wording. **Chose:** `verify`'s detail without its
  `input <target>:` prefix. **Alternatives:** the full `verify` line.
  **Why:** the tree line above already names the input. **Files:**
  `verify/produced_refs.py` (`pin_problems`). **Reverse:** prefix again. — kept
- **Q:** Change touches more than 5 files. **Chose:** proceed.
  **Alternatives:** stop and ask. **Why:** the owner said "run
  unattended"; the files are a new module set plus the docs sweep the
  close-out gate requires. **Reverse:** n/a. — kept
- **Q:** Re-hash the shown version's own `recipe.json` (adversarial
  review, `[ask-user]`; reverses a sentence of criterion 1).
  **Chose:** yes; the top version gets the same version-level checks
  as an input, and a failure stops the walk there. **Alternatives:**
  keep "`show` already read it". **Why:** reproduced: a tampered top
  recipe printed "unbroken" while `verify` exited 5, and one `show`
  printed two verdicts on the same bytes (v1 unbroken, v2 broken on
  v1's recipe). Cost is one small hash per version, shared with the
  memo. **Files:** `produced/chain_walk.py`, spec criterion 1.
  **Reverse:** start the walk from `entry.recipe` again. — kept
- **Q:** Caveat wording (adversarial review, `[ask-user]`; criterion 6
  pinned the text). **Chose:** `run verify --repo on each id above to
  re-hash`. **Alternatives:** `run verify to re-hash` (the whole
  archive: correct but can mean terabytes); keep `run verify --repo`.
  **Why:** `verify --repo` on the shown id re-hashes only its own
  files; the tree already names every id. **Files:**
  `cli/show_lineage.py`, `docs/cli.md`. **Reverse:** restore the old
  text. — kept
- **Q:** `check_version` duplicates `check_produced_input`'s version
  steps (review, `[ask-user]`; the plan kept `check_produced_input`
  unchanged). **Chose:** share two private helpers (resolve the
  version and its record; load its recipe) so both compose them in
  their own order; admit's order and exit codes stay as they are, and
  a parity test pins the walk's texts to `verify`'s. **Alternatives:**
  leave the duplication. **Why:** a check added to one path would
  silently miss the other. **Files:** `produced/chain_inputs.py`.
  **Reverse:** inline the helpers again. — kept
- **Q:** Check the shown version's own output files in the walk
  (adversarial round 2, `[ask-user]`; reproduced "unbroken" printing
  while `verify --repo` exits 5 on a deleted output). **Chose:** no;
  the docs say the walk covers the recipe chain, and the `files:`
  block and `verify --repo` cover the version's own files.
  **Alternatives:** lstat each recorded output under the top line.
  **Why:** the verdict is about lineage, not the version's files; a
  scope cut over another review round. **Files:** `docs/cli.md`, spec
  criterion 1. **Reverse:** run `check_entry_on_disk` over the top
  version's entries. — kept
- **Q:** An `OSError` listing a directory mid-walk (adversarial round
  2, `[ask-user]`; reproduced: a chmod-000 id directory aborts all of
  `show`, which never listed other ids before this spec).
  **Chose:** catch it in the walk as `problem: cannot read ...`.
  **Alternatives:** record in TODO Hardening beside `verify`'s same
  crash. **Why:** the owner's archive is on an SMB share that has
  stalled mid-write; that is not hand-planted content. `verify`'s same
  crash stays a TODO item. **Files:** `produced/chain_walk.py`.
  **Reverse:** drop the two `except OSError` blocks. — kept
