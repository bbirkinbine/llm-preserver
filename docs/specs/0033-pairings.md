# 0033 — Pairings

**Status:** shipped (PR #93)
**Last updated:** 2026-12-11
**Depends on:** 0031

## Goal

Record which engine commit ran which archived model files with which
launch settings, so an archived model can still be run after its
upstream engine moves on or disappears. This is ADR 0004 follow-on 2
(rules 1, 4–8, 10–12); the offline load test that turns a pairing from
`recorded` into `proven` is the next spec. A pairing is declared by the
human or the owner's agent and checked by the tool; the tool never
chooses an engine, a commit, or a launch line (rule 11). Every command
follows ADR 0005: one `--json` envelope, `--plan`, no prompts.

The first real use is the owner's archive: a local EXL3 derivative
with `turboderp-org/exllamav3` at `bd1f519` (already pinned in `sources/`),
and GGUF routes on llama.cpp with a driver-helper repo as a declared
dependency.

## Success criteria

1. **`pair add`** records a pairing under
   `pairings/<owner>/<repo>/<YYYY-MM-DD>-<engine>[-N]/`, keyed by the
   primary model file's model id (ADR 0003 ids, so a model's pairings
   are found by the same id). `<engine>` is the engine source repo's
   name (`llama.cpp`, `exllamav3`); `-N` makes a second pairing on the
   same day and engine distinct. The command is
   `pair add MODEL_ID --engine URL --commit SHA --file PATH:ROLE ...
   [--depends URL@SHA ...] [--launch TEXT | --launch-file FILE]
   [--note TEXT] [ARCHIVE] [--json] [--plan]`. One
   primary model id per pairing; companion files from other models are
   named as `OWNER/REPO/PATH:ROLE` (decided 2026-12-10).
2. **Model files.** Each `--file` names an archived file by path and
   one role from `primary | projector | draft | adapter | encoder | vae
   | other`; exactly one is `primary`. Files may come from any archived
   model (`OWNER/REPO/PATH:ROLE` for a companion). Each is stored as a
   `model-file` Reference (model id + path, pinned by the SHA-256 the
   model's record holds). A file with no recorded SHA-256 is refused.
   Local derivatives (spec 0032) are archived models and can be paired.
   A model or companion id spelled unlike its archived directory (case
   differs, as a case-insensitive filesystem allows) is refused at exit
   2 with the archived spelling, so every stored id resolves on every
   host. The same file named twice, by its own path and through
   `OWNER/REPO/PATH`, is refused (decided 2026-12-11).
3. **Engine and dependencies.** `--engine URL --commit SHA` and each
   `--depends URL@SHA` must be declared sources (`sources add`) with the
   commit already fetched; each is stored as a `commit` Reference and
   pinned with its submodule closure exactly as `sources pin` does
   (spec 0031). The same rules apply: full 40-hex SHA only, an
   undeclared URL refused with `sources add` in `next`, an unfetched
   commit refused with `sources sync` in `next`.
4. **Launch line.** `--launch TEXT` is stored
   verbatim and never parsed or rewritten. `--launch-file FILE` reads
   it from a file instead (its bytes stored verbatim, one trailing
   newline dropped), because real launch lines are full of quotes and
   `$VARS` that agents mangle as one argv string; giving both is
   refused (decided 2026-12-11). Patches of locally edited engine
   source and copied template files are a non-goal (decided
   2026-12-11).
4a. **Note.** `--note TEXT` stores free text verbatim beside the
   launch line, for what an agent rebuilding later would want and the
   tool does not record: the host's GPUs, driver, CUDA version,
   container image (for example "2x 24GB GPUs, driver 5xx, helper
   module loaded"). The tool never parses it (added 2026-12-10).
5. **Secret scan.** The launch line and the note are scanned before
   anything is written. A hit refuses the whole pairing, naming the
   input and line number, never the matched value. The scanner covers
   high-confidence shapes only: Hugging Face, GitHub, OpenAI, Anthropic,
   and AWS token formats; PEM private key blocks; `Authorization:
   Bearer` headers; and a key that is a secret name (`HF_TOKEN`,
   `API_KEY`, `--api-key`, `client_secret`, `password`, not one that
   only contains it like `--tokenizer`) assigned a non-trivial value in
   `KEY=VALUE`, `--flag=VALUE`, or `--flag VALUE` form, including
   values split across quoting, line continuations, and `${VAR:-VALUE}`
   defaults; `$VAR` references are not secrets. There is no override
   flag: a false positive is fixed by editing the input (decided
   2026-12-10). What the scan does not catch is documented in
   `docs/cli.md`; it is a guard against pasting a token, not a
   credential detector (scope cut by Brian, 2026-12-11, after two
   adversarial rounds showed heuristic rules trading misses for false
   positives).
6. **Checked before stored, all at once.** `pair add` refuses unless
   every listed model file is archived and its on-disk size matches
   the record, every commit is fetched, and the scan is clean; the refusal lists every problem in one run (exit 2
   for input problems, 5 for an archived file whose size disagrees
   with its record). `--plan` runs every check and writes nothing.
   Size, not a full re-hash, is checked at pair time; `verify` owns
   hashing, because re-hashing a 600 GB model on each `pair add` would
   make the command unusable (decided 2026-12-10).
6a. **Re-running is safe.** A `pair add` whose content matches an
   existing pairing of the same model (files and roles, commits,
   launch line, note) returns that
   pairing with `already_recorded: true` and writes nothing new; `-N`
   is only for different content. A pairing whose engine or dependency
   pin closure is partial is still written, and the run exits with
   `sources pin`'s partial code (5, then 3, then 4) with `sources pin`
   in `next`; re-running completes the closure (decided 2026-12-11).
7. **Never changed after.** A recorded pairing is immutable: there is
   no edit command, and a changed route is a new dated pairing. The
   directory holds `pairing.json` (`schema_version` 1, the source of
   truth) and a generated `PAIRING.md`.
8. **Coverage marks.** `status` marks every archived model that no
   pairing references (`unpaired`) and shows, for a paired model, its
   latest pairing and its state (`recorded` until spec 0034 adds
   `proven`). `show MODEL_ID` lists every pairing that references the
   model's files, with engine, commit, and role. Reverse links are
   derived by scanning `pairings/`, never stored (rule 12). A pairing
   whose engine or dependency pin has an incomplete submodule closure
   shows that state (`closure incomplete`) in `status`, `pair list`,
   and `verify`, derived from the pin records in `sources.json`
   (decided 2026-12-11).
8a. **Engine status.** `status` gains an engine-sources section when
   the archive has `sources/`: one line per declared source with its
   size, when it last synced (or "never"), its pin count, and how many
   pairings use it. Marking a failed sync needs `sources.json` to
   record failures, which it does not; that is queued in TODO.md
   (decided 2026-12-11).
   A source no pairing uses is marked `unpaired`, the engine-side twin
   of the model mark, so the two directions together answer "which of
   my models could I not run, and which engines am I keeping that
   nothing needs". `show` also takes a source URL and lists its pins
   and the pairings that use each. An archive without `sources/`
   prints no section (confirmed by Brian 2026-12-11). `status --models`
   shows only the model table (and skips the section's size walk);
   `status --engines` shows only the engine section; both flags, like
   neither, show everything (Brian, 2026-12-11, after the live check
   showed the size walk doubling `status` time on a network mount).
9. **`remove` respects pairings.** `remove` refuses to delete a model
   file any pairing references, naming the pairings; nothing is
   deleted in that run. There is no `--force`; a referenced file stays
   until a later spec adds pairing retirement (decided 2026-12-10).
10. **`verify` covers pairings.** For every pairing: `pairing.json`
    parses (a newer `schema_version` is reported as newer, not
    corrupt), each pinned commit still resolves in `sources/`, each
    referenced model file still exists in its record with the same
    SHA-256. Any failure exits 5 naming the pairing.
    `--quick` keeps all of these (they are cheap); `--repo` checks only
    pairings keyed by that model.
11. **`pair list [MODEL_ID]`** reads locally and lists pairings with
    engine, commit, primary file, dependencies, and state; `--json`
    gives the envelope with each `pairing.json` inlined.
12. **Docs.** `docs/cli.md` gains a `pair` section (including the
    secret-scan behavior and why a pairing cannot be edited);
    `docs/data-structures.md` documents `pairings/`, `pairing.json`,
    and the `model-file` Reference kind; README lists `pair`.

## Standing decisions

- Brian, 2026-12-11 (overnight): continue unattended using the
  orchestrator's recommendations. `[ask-user]` findings are resolved
  with the recommended option and logged here; each finished pass is
  committed on `spec-0033-pairings`. No push, PR, or archive writes
  without Brian.
- Pass 3a review, resolved overnight with the recommendation: (1)
  `verify` also confirms each referenced file is on disk with its
  recorded size (cheap, no hash, kept under `--quick`); (2) after
  `pull --replace` of a paired file, a pairing whose pinned SHA-256 is
  still held by a superseded copy in the record is intact, and verify
  names that copy, since the paired bytes are still archived. A
  `pull --replace` guard for paired files is queued in TODO.md.
- Pass 3b review, resolved overnight with the recommendation: a model
  with an unreadable pairing filed under it shows `unknown`, not
  `unpaired`, and one with a newer-schema pairing shows `newer
  pairing` (the tool cannot tell which is latest); a model paired only
  as a companion names the owning pairing as `<owner>/<repo>/<id>`; a
  declared source whose bare repo is missing or unreadable shows
  `missing`, not `0 B`. The engine section's size walk stays (8a); the
  loose-object growth that slows it on a NAS is queued in TODO.md.

## Non-goals

- Patches and copied files (`--patch`, `--dirty`, `--copy`): recording
  a build from hand-edited engine source, and storing chat templates
  or parser configs beside the launch line. A future possibility, not
  needed until a real pairing proves it needed; a fork or an unmerged
  PR branch is a declared source with a pinned commit and needs no
  patch (decided 2026-12-11). Adding them later bumps `pairing.json`'s
  `schema_version`.

- An archive marker bump: no released tool writes marker 3 yet
  (decided 2026-12-11).

- `pair test` and the `proven` state (spec 0034, ADR 0004 rule 9).
- Editing, retiring, or removing a pairing.
- Inferring a pairing from a running process, a shell history, or a
  container; the human or agent declares it.
- Parsing the launch line, or checking that the files it names were
  copied.
- Prebuilt engine assets (deferred by the ADR 0004 rule 3 amendment).
- `@namespace` produced artifacts (ADR 0006); local derivatives pair
  under their current ids.
- Tamper resistance against a hostile archive (AGENTS.md threat
  model). The secret scan protects the archive from the *inputs*.

## Notes

- No `pair add` on the owner's archive before pass 2's secret scan
  lands: pairings are immutable and cannot be removed, so a token
  pasted into a launch line or note would stay (decided 2026-12-11).

- Large: split into passes at plan time. A likely order: (1)
  `pairing.json` model, `model-file` Reference, `pair add` without
  the scan, plus `pair list`; (2) the launch-line and note scan; (3)
  `status` / `show` marks, `remove` guard, `verify`.
- The owner's inference host has no llama.cpp checkout today, so the first llama.cpp pairing
  needs the owner to say which commit the GGUF routes run.
- Hardware is recorded only as the free-text `--note` (criterion 4a,
  Brian 2026-12-10); ADR 0004 keeps hardware out of the structured
  record.
- `status` shows models only today; sources appear in `sources list`
  and `verify`. Criterion 8a closes that gap.

## External references

Retrieved in-session 2026-12-11.

- **GitHub token prefixes:**
  https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/about-authentication-to-github
  lists `ghp_` (classic PAT), `github_pat_` (fine-grained PAT), `gho_`
  (OAuth), `ghu_` (GitHub App user), `ghs_` (installation), `ghr_`
  (refresh). Since 2026-04-27 some new `ghs_` tokens use a stateless
  `ghs_APPID_JWT` form, so no fixed body length may be assumed. No
  license stated. Criterion 5.
- **Hugging Face tokens:** https://huggingface.co/docs/hub/security-tokens
  shows `hf_...` and `hf_oauth_...`; no length or alphabet is stated.
  No license stated. Criterion 5.
- **AWS key ids:**
  https://docs.aws.amazon.com/IAM/latest/UserGuide/reference_identifiers.html
  gives `AKIA` (access key) and `ASIA` (temporary STS access key) among
  the unique-id prefixes; no length rule is stated. No license stated.
  Criterion 5.
- **PEM framing:** RFC 7468 section 3,
  https://www.rfc-editor.org/rfc/rfc7468 : `preeb = "-----BEGIN " label
  "-----"`, exactly one space and five hyphens; private-key labels
  `PRIVATE KEY` and `ENCRYPTED PRIVATE KEY` (sections 10-11). IETF
  Trust; code components carry the Simplified BSD License. Criterion 5.
- **OpenAI, Anthropic, and the other body shapes:** gitleaks' default
  rules, https://raw.githubusercontent.com/gitleaks/gitleaks/master/config/gitleaks.toml
  (MIT, Copyright (c) 2019 Zachary Rice): `openai-api-key`
  (`sk-proj-`/`sk-svcacct-`/`sk-admin-` with the `T3BlbkFJ` marker, and
  legacy `sk-` + 20 + `T3BlbkFJ` + 20), `anthropic-api-key`
  (`sk-ant-api03-`), `anthropic-admin-api-key` (`sk-ant-admin01-`),
  `huggingface-access-token`, `huggingface-organization-api-token`
  (`api_org_`), `github-*`, `aws-access-token`, `private-key`. The
  scanner adapts these prefixes with minimum rather than exact body
  lengths, since a refusal with no override must not miss a variant.
  Criterion 5.
## Approved implementation plan

Approved by Brian 2026-12-11 with recommendations 1-5: (1) 8a without
sync-failure marks, queued in TODO.md; (2) no archive marker bump; (3)
an identical re-run returns the existing pairing; (4) a partial
closure still writes the pairing and exits with `sources pin`'s
partial code; (5) add `--launch-file`. The two [DECISION NEEDED] items
below are resolved by (1) and (2); the planner's other defaults stand
as written. The plan follows verbatim.

**Amended 2026-12-11 (Brian):** patches, `--dirty`, and copied files
moved to Non-goals. Pass 2 is only the launch-line and note scan;
every plan item below about `patch.py`, `copies.py`, `git.py`
`index_file`, `patch.diff`, `files/`, and their tests is withdrawn,
and `pairing.json` drops its `patch`, `copies`, and `dirty` fields.

### Spec read-back
I wrote this from the spec file alone. Spec 0033 adds `pair add`, which records that an engine commit, plus any dependency commits, ran a set of archived model files with a given launch line, patch, copied template files and free-text note. The record goes in an immutable dated directory under `pairings/<owner>/<repo>/`. Before anything is stored, the command checks that every file is archived (size, not hash), that every commit is fetched and pinned with its submodule closure, that the patch applies, and that a secret scan comes back clean. It reports every problem in one run. `pair list` reads pairings back. `status`, `show`, `remove` and `verify` learn about pairings through reverse links that are derived by scanning `pairings/` and never stored. Everything follows ADR 0005 (`--json` envelope, `--plan`, no prompts).

Gaps. The default after each one is what this plan takes; the bold items need confirmation at the plan checkpoint.
- Gap: `--file A/B/C.gguf:ROLE` is ambiguous. It can mean a path inside MODEL_ID, since GGUF repos use subdirectories, or a companion file `A/B` + `C.gguf`. Assumed: if the path is in MODEL_ID's record, it belongs to MODEL_ID. Otherwise the first two segments are read as a companion model id. If both readings resolve, the input is refused at exit 2 as ambiguous. ROLE is split off at the last `:`, and `--depends` is split at the last `@` (source URLs can never contain `@`).
- Gap: the spec does not say whether the `primary` file must belong to MODEL_ID. Assumed: yes. Duplicate `--file` entries and duplicate engine/depends `(url, sha)` pairs are refused at exit 2.
- Gap: ADR 0005 rule 6 (re-running is safe) clashes with "a second pairing the same day gets `-N`". **Assumed:** a re-run whose content matches an existing pairing of that model on any date returns `ok: true`, `already_recorded: true` and the existing id. Content here means files and roles, the commits, launch, note, dirty, and the hashes of the patch and copies. Nothing new is written, but the pin walk re-runs. `-N` applies only to different content. Numbering is bare, then `-2`, `-3`. The comparison ignores case, for case-insensitive filesystems.
- Gap: the spec does not say what happens when a pin's submodule closure is incomplete. "Exactly as `sources pin` does" covers pinning, but not whether the pairing is still written. **Assumed:** the pairing is written after the pins, and the run exits with `sources pin`'s partial code (5 > 3 > 4), with `sources pin` in `next`. A re-run is then idempotent and completes the closure. Note that `pair add` can fetch over the network for submodules, as `pin` does.
- Gap: exit precedence when exit-2 and exit-5 problems happen together. Assumed: 5 wins. Problems with the archive as a whole (marker or gate, unreadable `sources.json`, or git missing, which is exit 3) stop the run at once and are not collected.
- Gap: "the date" in the directory name. Assumed: UTC (ADR 0005 rule 8), with `created_at` stored in `pairing.json`.
- Gap: how `model-file` is encoded. A `Reference` has one `target` string. Assumed: `target = "<owner>/<repo>/<path>"`, which splits unambiguously because model id parts hold no `/`. `pin` is the lowercase 64-hex SHA-256, and `target_schema_version` is the record's `record_schema_version`. This keeps `Reference`'s field set and `ref_version` 1 unchanged. Adding a `path` field instead would write `path: null` into `sources.json`, which a spec-0031 tool (`extra="forbid"`) cannot read.
- Gap: a record entry with a SHA but `size: None`. Assumed: the file must exist, and the size check is skipped. A superseded copy (spec 0027) can be paired by its recorded path.
- Gap: "non-trivial value" for the generic secret rule is undefined. Assumed: after unquoting, the value is at least 16 characters from `[A-Za-z0-9._~+/=-]`, mixes letters and digits, and is not a `$VAR` / `${VAR}` reference or a placeholder. This keeps chat-template lines such as `eos_token = "<|im_end|>"` from tripping the scan; the spec has no override flag. Also proposed: flag URLs with userinfo (ADR 0005 rule 9). That is a small addition to the list in criterion 5.
- Gap: `--copy` has no size cap and no filename rules. Assumed: refuse at exit 2 above 16 MiB, and refuse a base name that is empty, `.`/`..`, or contains control characters. Each input is read once, and the same bytes are scanned, hashed and written, so there is no gap between check and use.
- Gap: the spec's External references leave out the OpenAI and Anthropic key formats and PEM framing (RFC 7468). The provenance rule then blocks implementing those patterns. Assumed: the human adds source URLs to the spec before pass 2.
- Gap: the exit code when `remove` refuses. Assumed: exit 2, the same as remove's other request refusals. A `pairing.json` that is unreadable or newer makes `remove` fail closed at exit 1, naming that pairing, because it cannot prove the file is unreferenced.
- Gap: verify's result for a newer `pairing.json`. Assumed: it is reported as newer, not checked, and exits 1 unless something exits 5, matching how a newer `sources.json` is handled. A `tests/` subdirectory, which spec 0034 adds inside the pairing directory, is ignored by verify.
- **[DECISION NEEDED] 8a, marked "proposed".** It needs confirmation at this checkpoint. Its "marked when … the last one failed" cannot be built today. `sources.json` stores only `last_synced_at` (successes), and `add` always sets it, so "never synced" almost never happens. Recording sync failures means a new `sources.json` field, a schema bump from 1 to 2 (because of `extra="forbid"`), and a change to `sources/sync.py`. Default: confirm 8a without failure tracking. Each source shows size, last synced (or "never"), pin count, pairings using it, and `unpaired`. Sync-failure marking goes to TODO.md.
- **[DECISION NEEDED] marker and release timing.** Only `v0.1.0` is tagged; there is no `v0.2.0` yet. A tool built from main today (marker 3) does not know about pairings, so its `remove` could delete a paired file. ADR 0004 rule 12 calls for exactly one bump. Default: no marker bump, and tag `v0.2.0` only after 0033 merges. The alternative is to bump to 4 with `min_reader_version` 3, which touches `archive_marker.py` and the marker tests.

### Files to touch
New package `src/llm_preserver/pairings/` (estimated line counts, each file under 300):
- `__init__.py` (~30): re-exports.
- `models.py` (~150): `PairingFile` (`schema_version` 1, `id`, `model_id`, `created_at`, `engine: Reference`, `depends: list[Reference]`, `files: [{role, ref}]`, `launch`, `note`, `dirty`, `patch: StoredFile|None`, `copies: list[StoredFile]`). `Role` is a Literal of the 7 roles. A validator requires exactly one primary. Includes `load_pairing`, which reports a newer schema as newer, never as corrupt (#69 precedent).
- `paths.py` (~120): `pairings/` root, building the directory name (engine = the repo part of the layout key), `-N` allocation ignoring case, and a walk that refuses symlinks, modelled on `iter_model_dirs` and skipping `.tmp-*`.
- `inputs.py` (~140): parses `--file`, companion resolution and ambiguity, and `--depends`.
- `checks.py` (~220): `Problem(code, input, detail)`. Checks model files (record lookup, SHA present, lstat without following symlinks plus size compare) and commits (`parse_source_url`, `find_entry`, `has_commit`, `tag_refusal`, `next` steps). Collects every problem and never raises one at a time.
- `add.py` (~220): `add_pairing(root, request, plan, policy, on_event) -> PairResult`. Order: gates, parse, all checks, idempotency match, then (unless `--plan`) `pin_source` for each commit, write. `PairResult.to_dict()` becomes the envelope `data`.
- `store.py` (~130): writes `pairing.json` (canonical sorted, indent 2), `PAIRING.md`, `patch.diff` and `files/` into `pairings/<o>/<r>/.tmp-<pid>/`, fsyncs, then renames. If the final name is taken, it moves to the next `-N`.
- `render_md.py` (~90): `PAIRING.md`. The launch line goes in a code fence longer than any backtick run inside it. Shown text passes through `clean_text`.
- Pass 2: `patch.py` (~110), `copies.py` (~80), `secret_patterns.py` (~120: pattern table, with provenance header comments from pages fetched in-session), `secret_scan.py` (~200: joins continuation lines, unquotes adjacent quoted pieces, splits `export`/`--flag=`/`KEY=`, reports input name and line number and never the value).
- Pass 3: `index.py` (~170): scans all pairings and provides by-model, by-(model, path), by-(model, sha256) and by-source-url lookups, latest-per-model, and the unreadable/newer lists.

Existing files:
- `src/llm_preserver/references.py`: `kind: Literal["commit", "model-file"]`, plus a model validator that checks pin shape and target shape for each kind.
- `src/llm_preserver/sources/git.py` (274 lines; about 285 after): `run_git(..., index_file: Path | None = None)` sets only `GIT_INDEX_FILE`, which the patch check needs. The temp index lives in the system temp directory, never in the archive. This goes in pass 2.
- `src/llm_preserver/cli/pair_cmd/__init__.py` (~25, registers `pair_app`), `add.py` (~190), `list_cmd.py` (~110). They reuse `Outcome`, `run_command` and `event_sink` from `cli/sources_cmd/output.py`, and `JsonOption`/`PlanOption` from `cli/sources_cmd/add.py`. Schemas: `llm-preserver.pair.add/1` and `llm-preserver.pair.list/1`.
- `src/llm_preserver/cli/__init__.py`: import `pair_cmd`.
- `src/llm_preserver/cli/archive_cmds.py` (190 lines): move `show` into a new `cli/show_cmd.py` (~150) to stay under the 300-line limit. `status` gains a `pairing` column (`unpaired`, or `<latest id> recorded`).
- New `src/llm_preserver/cli/status_sources.py` (~90): the 8a engine section, reusing `sources.listing.list_sources`. Printed only when `sources/` exists.
- `src/llm_preserver/remove/plan.py` (223 lines): a call to a new `remove/pairing_guard.py` (~70). It matches a planned recorded file by (model, path) or (model, sha256), so a superseded copy that a pairing pins by SHA is also protected. `cli/remove_cmd.py` maps the refusal to exit 2 and lists the pairings.
- `src/llm_preserver/verify/pairings.py` (~170) and `cli/verify_cmd/pairings.py` (~80). `cli/verify_cmd/command.py` (185 lines) calls them; `--repo` limits the checks to pairings keyed by that model.
- Docs (pass 3): `docs/cli.md` gets a `pair` section (secret scan, immutability, idempotency, network fetch for submodules, the `migrate --to` limit that `pairings/` is not copied) and updates to status/show/remove/verify. `docs/data-structures.md` gets `pairings/`, `pairing.json` and `model-file`, and replaces "only the commit kind exists so far". README lists `pair`. Fix the garbled 0031 references to "spec 0032 (number later taken…)" at lines 70, 208, 229, and its claim on line 234 that pairings adds `schema`. Plus TODO.md, the AGENTS.md current-state block and `docs/session-notes.md` at close-out.

Superseded tests:
- `tests/test_references.py::test_kinds_later_specs_define_are_refused_for_now`: retarget by dropping `"model-file"` from the parametrize list. Test-first edits this; it does not delete it.
- `tests/test_cli_show.py` keeps passing after `show` moves; it imports through the CLI. No change expected.
- `tests/test_cli.py` status tests: test-first greps for exact-row or header asserts and edits any the new column breaks.

### Order of operations
Each pass: test-first, then red output shown, then implement, then `/review-check` green, then checkpoint.

**Pass 1: a vertical slice an agent can run.**
1. Test-first writes:
   - `tests/test_references.py`: edit for the `model-file` kind.
   - `tests/test_pairings_model.py`: round trip, exactly one primary, newer reported as newer.
   - `tests/test_pairings_inputs.py`: companion and ambiguity rules, splitting at the last `:` and `@`.
   - `tests/test_pairings_add.py`, using `sources_shapes` file:// upstreams. Covers: directory name, date and `-N`; the collected-problems list with 2-vs-5 precedence; refusing a file with no SHA; size mismatch exits 5; undeclared URL gives `next` `sources add`; unfetched commit gives `next` `sources sync`; abbreviated SHA; pins created with closure; `--plan` writes nothing (tree snapshot); idempotent re-run; a local derivative can be paired; a failed write leaves no partial directory.
   - `tests/test_cli_pair.py`: one wiring test each for `pair add` and `pair list`. Envelope fields are pinned; exit codes match with and without `--json`; `click.unstyle` is used.
2. Implement `references.py`, `pairings/{models,paths,inputs,checks,add,store,render_md}.py` and `cli/pair_cmd/`. `pair list` reads directories directly; the shared `index.py` arrives in pass 3. Runnable: `pair add … --json` and `pair list` against a real archive.

**Pass 2: patch, copies, secret scan.**
0. Before tests: the human adds the missing External references. A spike confirms that `git --git-dir=<bare> read-tree <sha>` followed by `apply --cached --check` with `GIT_INDEX_FILE` works on a bare repo with git 2.32+. Fallback: add `--work-tree=<empty tmp>`.
1. Test-first writes:
   - `tests/test_pairings_secret_scan.py`: every kind, split across quotes, `${VAR}` not flagged, `export` and `--flag=` forms, line continuations, PEM block, Bearer header, generic assignment. The jinja `eos_token` line is not flagged. Both the exception text and the envelope are asserted to omit the value.
   - `tests/test_pairings_patch.py`: clean apply, rejected apply exits 2, `--dirty` without `--patch` exits 2, a binary patch, no `index` file appearing in the bare repo.
   - `tests/test_pairings_copies.py`: base name, duplicate refused, hashes recorded, size cap.
   - One CLI wiring test: a secret in `--launch` refuses at exit 2 and nothing is written.
2. Implement `git.py` `index_file`, `pairings/{patch,copies,secret_patterns,secret_scan}.py`, and extend `checks.py`/`add.py`/`store.py`/the CLI flags. Fetch the token-format pages in-session and pin them in header comments.

**Pass 3: the archive reports coverage.** Confirm 8a scope first.
1. Test-first writes:
   - `tests/test_pairings_index.py`: lookups, latest ordering, unreadable and newer pairings.
   - `tests/test_remove_pairings.py`: whole and pattern removal refused with nothing deleted; a superseded copy protected by SHA; fail closed on an unreadable pairing. Plus one CLI wiring test in `test_cli_remove_guards.py`.
   - `tests/test_verify_pairings.py`: each failure exits 5 naming the pairing; a changed `patch.diff`/copy hash; a missing pin ref; record SHA drift; `--quick` keeps every check; `--repo` scope; newer schema. Plus one wiring test in `test_cli_verify_pairings.py`.
   - `tests/test_cli_status_pairings.py`: `unpaired`, latest plus `recorded`, the 8a section shown only with `sources/`.
   - `tests/test_cli_show_pairings.py`: lists engine, commit and role; `show URL` for 8a.
2. Implement `index.py`, the remove guard, verify for pairings, the status column and engine section, and the `show` move and pairing section. `pair list` moves onto `index.py`.
3. Sweep the docs (the list above). Grep `docs/`, README and TODO for `0033`, "pairings is now unnumbered", and "only the `commit` kind".

### Risks / open questions
- **Secret-scan false positives with no override.** Copied upstream chat templates are the main exposure. The value-class rule is the mitigation, and pass 2's test corpus should include real template shapes.
- **`pull --replace` of a paired file.** The path then holds new bytes and verify exits 5. The guard protects the old copy by SHA. Should `pull --replace` refuse paired files? That is not in this spec; record it in TODO.md.
- A dirty submodule's own changes are not in the parent's `git diff --binary`. Document it; per-dependency patches are out of scope.
- Race between `pair add`'s check and a concurrent `remove`. The archive is trusted and single-user (AGENTS threat model); record it in Hardening if a reviewer raises it.
- `status` now walks `pairings/` and sums `sources/` sizes on every run. That is cheap at archive scale, but on a NAS 8a's size walk is the slow part.
- `--launch TEXT` as an argv string is a quoting hazard for agents. A `--launch-file` would fix it but is not in the spec.
- The idempotency and partial-closure defaults change what an agent sees, so confirm them at the checkpoint.
- This touches far more than 5 files (AGENTS.md stop-and-ask rule), so this plan is the approval point.

### Out of scope (won't touch)
- `pair test`, the `proven` state, and writing `tests/` (spec 0034).
- Editing, retiring or removing pairings; `remove --force`.
- `llm-preserver schema <name>`: 0033 takes flags, not an input file.
- `--json` for `status`, `show`, `verify` and `remove` (the queued retrofit).
- Recording sync failures in `sources.json`, unless 8a is confirmed with it.
- `migrate --to` copying `pairings/`; `pull --replace` guards; release-asset references; `@namespace` ids.
- Tamper resistance against a hostile archive.
