# 0032 — Migrate Keeps Local Derivatives In Place

**Status:** shipped (PR #91; running migrate on the owner's archive owed)
**Last updated:** 2026-12-10

## Goal

`migrate` (spec 0017) refuses the whole run when any artifact has no
recorded `source_repo`, because moving files needs a claim about which
repo they came from. That blocks archives that hold models the owner
made themselves: a local quant or LoRA has no hub repo, and its record
says so with `local_derivative: true` (a field the record schema keeps
under `extra="allow"`). Such an artifact already lives in its own
record's directory, so the answer to "which repo do these files belong
to" is the record's own id. Teach `migrate` that one rule so a
conversion can proceed, and leave every other missing-source case
refused as before. Engine sources (spec 0031) need the archive
migrated first, so this unblocks them on archives that hold local
derivatives. Approved by Brian 2026-12-10 as a narrow fix ahead of the
produced-artifacts work (ADR 0006), which can later re-home these
records under `@<namespace>/`.

## Success criteria

1. An artifact with no `source_repo` whose record entry carries
   `local_derivative: true` (the JSON boolean, not a string) is treated
   as belonging to its record's own `hub_id`: `migrate --plan` and
   `migrate` leave its files where they are, and the run does not
   refuse.
2. Its record entry is otherwise unchanged by a migration: the
   `local_derivative` flag and every other field the schema does not
   name (for example `conversion_source_repo`, `converter_revision`)
   survive byte-for-byte in value.
3. An artifact with no `source_repo` and no `local_derivative: true`
   (absent, `false`, or a non-boolean such as `"true"`) is still
   refused with today's message naming the directory.
4. The flag never moves a file. A local-derivative artifact stays in
   the directory of the record that lists it, even when that record
   also holds hub artifacts that migrate moves elsewhere; those other
   artifacts migrate exactly as before.
5. An archive whose only blockers were local derivatives migrates
   end to end, and `verify` afterwards reports the local derivatives
   intact.
6. `docs/cli.md` (migrate) and `docs/data-structures.md` document
   `local_derivative` as a recognized optional artifact field and the
   rule above.
7. An archive whose directories are already converted but whose marker
   is still below the layout version (2) is not a dead end. An
   unscoped in-place `migrate` with nothing to move says
   so, then raises the marker to 2, behind the same confirmation as
   any migration (`--yes`, or the interactive confirm); `--plan` says
   the marker would be raised and writes nothing; `--repo` never
   raises it (unchanged). A marker already at or above 2 is left
   alone and the run prints only "nothing to migrate". Without this,
   the `sources add` hint "run 'llm-preserver migrate'" leaves the
   archive at marker 1 forever. <!-- added 2026-12-10 after a
   read-only `migrate --plan` probe on the owner's archive found an
   empty plan; flagged to Brian at the checkpoint -->


## Non-goals

- No new record schema version and no tool command that writes
  `local_derivative`; it stays a hand-written field the tool reads.
- No re-homing under `@<namespace>/` (ADR 0006's produced-artifacts
  spec).
- No change to how `verify`, `status`, or `remove` treat these records.
  (`pull` changes in one narrow way: review decision B below.)
- Running `migrate` on the owner's real archive: that is a separate,
  explicitly approved step after merge.

## Notes

- Found 2026-12-10 by `migrate --plan` on the owner's archive during
  spec 0031's live run: three `local-private/...` records (one EXL3
  quant, two LoRAs) each hold one `hf-snapshot` artifact with
  `source_repo: null` and `local_derivative: true`, each in its own
  top-level directory.

## Review decisions (approved by Brian 2026-12-10)

- **A. A flagged artifact that also records a `source_repo` refuses
  the run**, naming the directory and saying how to fix the record.
  Without this, `migrate` moved the files into the upstream's
  directory, merged them into its record, and dropped the flag and the
  hand-written provenance fields.
- **B. `pull` never adopts a flagged entry.** Its v1-era rule (a
  same-format artifact with no `source_repo` is this pull's own
  history) skips an entry with `local_derivative: true`, so a later
  pull of a hub repo whose record also lists a kept derivative adds a
  separate artifact instead of folding hub files into the derivative.
- Also from review: a stale-marker raise is refused, naming the
  directories, when any still read as unmigrated, and the marker is
  re-read after writing so a failed write exits 1 instead of claiming
  success.

## Standing decisions

- Commit and push on this branch are granted for this feature (Brian,
  2026-12-10: "you can always commit and push the work so far").
  Merge stays Brian's.
