# TODO

What's next, in rough order. Feature detail lives in
[`docs/specs/0000-product.md`](docs/specs/0000-product.md) (roadmap)
and the numbered specs; this file is the short-term working list.
Check items off as they ship; update when priorities shift.

## Ready to implement

- [ ] **0016 artifact classification and lineage** — specced and
  planned 2026-08-06; ADR 0002 accepted. Taxonomy settled
  (`adapter | quant | full-weights | unknown`), every design question
  resolved in the spec's `## Implementation plan`. Shipping in two
  PRs: **(a) docs + ADR + spec**, which document behavior that already
  exists and need not wait, then **(b) implementation** as four
  checkpointed passes — schema v3, classifier + pull wiring,
  derivation + prose, hardening + docs sweep. Phase 2 (`status` shelf
  view, criterion 4) follows separately. Companion doc
  [`docs/what-to-archive.md`](docs/what-to-archive.md) answers the
  live question ("I have a Q4 — what else do I need?") against today's
  tool.

## Hardening (independent of any spec)

- [ ] **Spec 0039 review notes (archive trusted, so deferred).**
  `verify` crashes (`ValueError` from `split_model_file_target`) on a
  hand-edited recipe input with an `@` target and its `version`
  reference removed; the lineage walk reports it as a problem.
  Neither `verify` nor the walk compares a recipe input's
  `version.target` with its file target's home (only the pins), so a
  hand-edited `version.target` naming another version goes unnoticed.
  A hand-edited recipe with no inputs (admit refuses one) gets the
  vacuous verdict `unbroken back to hub hashes (0 step(s), 0 hub
  root(s))`. `verify` checks an edge's file entry before the input
  recipe's bytes while the walk checks the version first, so with two
  breaks on one edge the two can name different problems (both say
  broken); with a newer input recipe and a broken file entry the walk
  says `not fully checked` where `verify` says broken. `verify --repo`
  on a produced id still crashes with `PermissionError` when an input
  id's directory cannot be listed (the walk now reports it as a
  problem); give `verify` the same treatment.

- [ ] **Spec 0034 review notes (archive trusted, so deferred).** A
  hand-edited `last_sync_failure.at` without a timezone makes the
  `failed_since_success` comparison raise `TypeError`, and `status`
  stops after its first line instead of printing an error line in the
  engine section. `failure_text` redacts userinfo and collapses
  whitespace but strips no other control characters; every current
  error source already runs `clean_text`, so this only matters if a
  future one does not. The `min_reader_version` writer rule (raise it
  for a field that adds references) is prose only; a test that fails
  when a new reference-bearing pairing field ships without a raise
  would enforce it.

- [ ] **Engine-source tamper resistance** (found 2026-12-10 by the spec
  0031 pass 1 adversarial reviews; out of scope by decision, since the
  archive is trusted). An attacker with write access to `sources/` can:
  plant a `commondir` file (git reads another directory's config,
  bypassing the repo-config check, and `git init` writes outside
  `sources/`); symlink `objects/` or `refs/` inside a bare repo (fetch
  writes through it); rewrite the config after the check during a long
  fetch (check-then-use race). Separately, git's default
  `http.followRedirects=initial` lets an upstream redirect a fetch to
  another https host. Candidate fixes: an lstat allowlist of a
  tool-created repo's entries, and `-c` overrides that empty
  command-running keys (`core.alternateRefsCommand`, `core.fsmonitor`,
  `core.gitProxy`) on every call. Reproduction scripts were in the
  session scratchpad, not the repo.

- [ ] **`compose_replace_hint`'s `glob.escape` is unpinned** (found
  2026-11-29 by a spec 0028 mutation run; predates 0028). Replacing
  `glob.escape(hub_path)` with `hub_path` in
  `cli/resume_hint/recovery.py`'s spec 0027 replace hint left every test
  green. A changed file named with `[` or `*` would get a `--replace`
  pattern that matches nothing, or more than intended. Add a test with a
  glob-metacharacter filename to the 0027 hint tests.
- [ ] **`hub/client.py` is at 297 lines** (2026-12-10, spec 0030).
  Spec 0030's pass 0 moved the discovery bodies to `hub/metadata_calls.py`,
  and its new `download_plain_http` / `requested_transport` filled the room
  back up. Split before the next change lands there, e.g. the download
  methods into `hub/downloads.py`. Keep every `hf_hub_download` /
  `try_to_load_from_cache` call site where the contract tests patch it.
- [ ] **Plain HTTP by default for network-mounted archives** (queued
  2026-12-10 from spec 0030 / issue #85; a declared non-goal there).
  Xet produced a different wrong hash on each attempt at the same shard
  writing to a CIFS share, and plain HTTP was correct. Spec 0030 retries
  a mismatched file once over plain HTTP; this would avoid Xet up front
  when staging sits on a network filesystem. Needs platform-specific
  detection (`statfs` `f_fstypename` on macOS, `/proc/mounts` on Linux)
  and a policy decision on the throughput cost. `HF_HUB_DISABLE_XET=1`
  covers it by hand today.
- [ ] **Controlled Xet-to-CIFS test** (human, hardware; issue #85). Pull
  the same large Xet-backed shard to local disk and to the CIFS share
  with hf-xet 1.8.2, several times each, to separate an Xet regression
  from SMB backpressure. The record's per-file `client_versions` (spec
  0030) say which archived files came through which client.
- [ ] **A hash-less file moved in just before a crash blocks the
  re-run** (found 2026-11-20 by the spec 0027 review tests; predates
  0027). The move phase moves files one at a time and writes the
  record last. If a pull crashes after moving a new file whose hub
  entry has no SHA256 (a plain git file), the re-run finds it on disk
  and unrecorded. Spec 0003's adopt-by-hash rule refuses it at exit 5
  ("exists on disk but is not in the record"), because there is no hub
  hash to adopt it by. The only way out is to delete it by hand. A
  name-and-size match against the hub, the same best effort hash-less
  re-pulls already use, would let the re-run adopt it. That is a
  decision about how far to trust a size match on a file with no hash.

- [ ] **Stale record example in `docs/data-structures.md`.** The
  example record still claims `record_schema_version: 2` and has the
  pre-ADR-0003 shape (`hub_id` differs from `source_repo`, no
  `base_model` / `base_model_source`), and the `ModelRecord` class
  diagram lacks the v3 lineage fields. Docs-only; found while bumping
  the schema to v4 for #69.

- [ ] **Stale cache-import wording in source comments.** Cache import
  was withdrawn 2026-11-05 (0000 non-goals), but docstrings still name
  it as a live case for the `unverified` provenance value and for
  hashless records: `records/schema.py` (three places) and
  `verify/core.py`. Comment-only; reword to "reserved; no current
  writer" or "an empty record".
- [x] **`specs-status.sh` did not strike through a `shipped (PR #N)`
  spec** — fixed 2026-09-23 by teaching status ranking, row rendering,
  and summary counts that `shipped (PR #N)` is a shipped status. Found
  alongside the `(blocked)` bug fixed on spec 0018's branch,
  2026-08-12. The renderer and ranker matched only the bare word
  `shipped`, while the dependency checker already handled `shipped *`;
  every dashboard path now uses the same rule. Regenerating the
  dashboard struck through and grouped specs 0013–0015 and 0018–0022
  with the other shipped work.

- [x] **EOF at the interactive file-listing prompt exits 1, not 2** —
  *Closed by spec 0021*, which had to answer the same question for `q`
  and settled both with one rule: on a terminal EOF is that prompt's
  decline (exit 0, `nothing pulled: …`); with no interactive stdin it
  is the scripted fault below (exit 2, naming `--include` /
  `--whole-repo`). The fix landed in `_ask`, the sole prompt call for
  all three listing paths, so the pipe, fits and windowed frames share
  it. Original report:
  found by spec 0018's plan round, 2026-08-12, pre-existing.
  `prompt_for_selection` calls `typer.prompt` with no
  `except typer.Abort`, and `run_pull`'s try block catches only
  `KeyboardInterrupt` / `ArchiveError` / `PullError`. So a
  non-interactive pull that reaches this prompt dies with click's
  standalone `Aborted!` on stderr and exit 1 — exactly the
  "undocumented exit 1" that `confirm_or_stop`'s own docstring
  (`cli/pull_exec/prompts.py:24-26`) says scripted pulls must never
  hit. Every other confirmation on this flow maps to `PullUserError`
  and exit 2. Fix is one `except typer.Abort` naming the bypass
  (`--include` or `--whole-repo`), plus a row in `docs/cli.md`'s exit
  table. Deliberately **not** taken on spec 0018's branch: it is a
  behavior change to a shipped path and deserves its own test and
  changelog line rather than riding a listing change.

- [x] **`remove` could not delete locked payload on an SMB archive** —
  fixed 2026-08-11. `remove/execute.py` unlinked with a plain
  `Path.unlink()` and no file-flag handling; ADR 0001's payload lock
  comes back as the BSD immutable flag (`uchg`) over SMB, and
  `unlink(2)` on an immutable file fails with EPERM. Because `remove`
  deletes the record *first* (crash-safe order, spec 0010), it would
  have destroyed a model's source of truth and then failed on its first
  weight, orphaning the payload. Found while fixing the same bug in
  `migrate`; both now share `file_locks.py`, and
  `tests/test_remove_immutable.py` pins that nothing survives under
  `models/`. Pre-existing on `main`, unrelated to spec 0017's design.

- [ ] **`tests/test_cli_pull_listing_tty.py` sits at exactly 300 lines**
  (spec 0021, 2026-09-03). Compliant with the cap and with zero
  headroom, so the next test added there splits the file first. The
  natural seam is the one 0018 already used: the fits-frame tests away
  from the roll-up and window frame tests.

- [ ] **`discover`'s tree frame overruns the terminal — spec 0015 bug,
  found in live use 2026-08-11** (the live terminal check session 18
  deferred). `tree_chrome_lines`
  (`src/llm_preserver/discover_render.py:179`) charges the header,
  breadcrumb, ancestry ladder, `down —` label, pull line, footer,
  prompt and a 2-line reserve — but **not the per-relation section
  labels** (`quantized versions:` etc.) that `render_tree_page` prints
  at line 264, nor the leading separator. Measured on a real 187x63
  terminal: `Qwen/Qwen3-Coder-30B-A3B-Instruct` has three relations, so
  the frame printed 62 lines against a budget that believed 56 rows
  fit; with a two-line shell prompt that is 64 on a 63-line screen and
  the top scrolls away — exactly what windowing exists to prevent, and
  unrecoverable under `screen`. Fix: charge one line per distinct
  relation label in the visible window (they are known before the frame
  renders) plus the separator, and re-check the reserve. Same class as
  session 18's own finding — count *physical* lines — missed because
  every test used a single relation, where one label hides inside the
  reserve. Belongs on its own branch, not spec 0017's.

- [ ] **Atomic `save_record`** (queued from spec 0025): write the
  record to a temp file in the model directory, then `os.replace` it.
  A concurrent `status` or `verify` can today read a half-written
  `MODEL-RECORD.md` while a pull saves it. Cheap; kept out of 0025 so
  that diff stays one idea. The manifest's anticipated record hash
  (spec 0009) must still match the bytes that land.

- [ ] **`remove` honors the pull marker** (queued from spec 0025):
  `remove` of a repo while a pull of it runs deletes payload and record
  under the pull. Refuse when `.staging/<owner>/<repo>/.llm-preserver-pull.json`
  is held, reusing `pull_claim`'s read/validate/stale logic and
  `PullInProgressError`. Same posture: a foreign host's marker is
  reported, never cleared.

- [ ] **Carried license entries are not path-validated** (spec 0038
  review round 1; trusted archive, so deferred). A produced input's
  `license_files` entries are trusted for `model_id` and `source_path`
  (`RecipeLicenseFile` validates only `stored_as`). A hand-edited input
  recipe with `..` in either raises a traceback at `admit` instead of
  a named exit-2 problem. Validate both as `stored_as` is validated.

- [ ] **`FileEntry._path_stays_in_model_dir` is called across modules**
  (spec 0038 review round 1): `produced/recipe_parts.py` calls the
  private validator to check `stored_as`. Make it a public function
  of `records` and call that.

## Next spec (0042) — pick one

Engine-source preservation is the recommended next track (ADRs 0004,
0005, 0006 accepted 2026-12-10). Its specs run in this order; each
follows the ADR 0005 agent-first contract (`--json`, no prompts,
`--plan`) from its first version, and ADR 0004 rule 12 (every
structure versioned, every cross-link pinned).

- [ ] **Release assets for engine sources** (deferred by the ADR 0004
  rule 3 amendment): only if an engine the owner depends on cannot be
  rebuilt from source without its prebuilt wheels or kernels. Use an
  existing CLI, not a hand-built forge API client.
- [ ] **Interactive listing TUI** (promoted from smaller items —
  consolidated here from its duplicate smaller-item entry): after
  0006's live testing, the numbered-pick UX is workable but the scroll
  pain is real. Spec
  0015 took the `discover` half of this (windowed frames, `b` to
  step back, numbers that never renumber) with no new dependency,
  and spec 0018 took `pull`'s file listing (directory roll-up plus
  a paged full listing behind `f`). What remains for a TUI is the
  nice-to-haves a plain-print flow cannot do — arrow-key highlight,
  type-to-filter — plus the match-preview loop declined at 0018's
  design checkpoint (show what a typed pattern matched, and let the
  human accept or edit it before the plan runs). A dependency such as
  `textual` or `prompt_toolkit` must pass dependency hygiene first, and
  the design needs a pipe-testable fallback for dumb terminals.

Artifact classification and lineage moved out of this list on
2026-08-06 — it is now spec 0016, above. Two ideas from the original
queue entry did **not** make the spec and stay open here:

- [ ] **Canonical-roots shelf**: promote common roots (Qwen / Llama /
  Mistral base and instruct) into a curated set worth holding on their
  own, independent of what derives from them. Dropped from 0016 as
  curation policy rather than classification.
- [ ] **Size-ratio threshold** as an adapter marker ("safetensors far
  smaller than the claimed base"). 0016 keeps it only as a fallback
  behind `adapter_config.json` and requires a stated threshold plus an
  `unknown` verdict; if the config marker proves sufficient in
  practice, drop the heuristic entirely.

## Shipped

- 0040 Remove runtime views and `discover --match-ollama` (PR #106):
  the `views` command, `discover --match-ollama` (with `--search` and
  `--limit`), `migrate --view-dest`, the Ollama store reader, and
  `docs/ollama-hybrid.md` are gone; the tool no longer arranges files
  for a runtime, and the agent that builds one copies or links model
  files itself. The Ollama-name hint on `pull` stays, reduced. No
  archive format change; a golden test pins `status`, `show`, and
  `verify` output. Spec 0002 superseded. README, `docs/agents.md`, and
  the opening of `docs/cli.md` rewritten for the personal-tool,
  agent-first framing. Version 0.6.0.
- 0039 Lineage walk in `show` (PR #103): `show @NAMESPACE/NAME`
  prints a `lineage:` block per version, every recipe input down to
  the hub files, with one verdict (unbroken, complete but not
  hub-verified, not fully checked, broken) and a caveat that it
  checked records, sizes, and pins, never model-file bytes. Each step
  makes `verify`'s checks in `verify`'s words; the shown version's own
  recipe is re-hashed; `(see above)`, cycles, unparseable targets, and
  unreadable directories are reported, never a crash. `show` exits 0.
  Version 0.5.2.
- 0038 Stored aux inputs and copied license files (PR #100):
  `admit --store-aux` keeps a copy of an auxiliary input under
  `recipe/auxiliary/`; every version copies its inputs' license files under
  `recipe/licenses/<owner>--<repo>/`, carried through chains, with a
  `<sha12>/` path when two differ. Recipe schema 2 (min reader 2); the
  identity ignores format fields and license data. `verify` checks the
  copies; a recipe input from a newer version is not fully checked
  (exit 3). Version 0.5.0. Owed: upgrade every host, then a live
  `admit` with `--store-aux` and an input carrying license files.

- 0037 Pairings and pair test on produced versions (PR #99): a
  pairing may name files of a produced version, as the primary filed
  under `pairings/@NS/NAME/` or as a companion; each produced file is
  pinned by its SHA-256 and its version's recipe SHA-256.
  `pairing.json` schema 2 only when a produced file is present.
  `pair test`, `pair list`, `status`, `show`, `verify` read them;
  `remove --version` refuses a paired version. Version 0.4.0. Owed:
  upgrade every host, then a live produced pairing and `pair test`.

- 0036 Produced artifacts, first half (PR #97): `admit @NS/NAME`
  archives a model the owner made as an immutable version under
  `models/@NS/NAME/v<N>/`, with a recipe naming archived inputs, the
  pinned tool commit, the command, configs, and hashed auxiliary
  inputs; identical re-admission is a no-op. The first `admit` raises
  the archive marker to 4 (older tools refuse the archive); record
  schema 7. `status`, `show`, `verify` read versions; `pull` refuses
  `@` ids; `remove` guards recipe inputs and removes whole versions.
  Version 0.3.0. Owed: upgrade every host, then the first real `admit`.

- 0035 Pair test (PR #95): `pair test` runs a declared script once
  under bubblewrap (loopback only, archive read-only, listed host
  daemon sockets hidden), matches stdout against one rule, and writes
  a versioned result into the pairing's `tests/`, pass or fail; a
  passing result makes the pairing `proven`, shown by `status`,
  `show` and `pair list`. Closes the "Offline load test" item (ADR
  0004 follow-on 3) and the superseded "Smoke test" item. Linux with
  `bwrap` only. The first real run passed on the owner's archive
  (2026-12-12), leaving one pairing `proven`.

- 0034 Source upkeep (PR #94): `sources sync` records a failed sync
  (`last_sync_failure`) and `status`, `sources list`, and `show` say
  so; fetches stay packed (`-c fetch.unpackLimit=1`); `pair list`
  prints the note; `verify` checks a pairings-only archive.
  `sources.json` (schema 2) and `pairing.json` gain
  `min_reader_version`: newer files within it are read, never
  rewritten (ADR 0004 rule 12 amended). Closes the three smaller items
  "verify skips pairings on an empty archive", "keep source repos
  packed", and "record sync failures". Every host using the archive
  upgrades once after merge.

- 0033 Pairings (PR #93): `pair add` records which engine commit (and
  dependency commits) ran which archived model files, with a verbatim
  launch line and note, after checking every file against its record
  and every commit against the declared sources; a secret scan refuses
  a launch line or note carrying a token. Pairings are immutable under
  `pairings/`. `pair list` reads them; `remove` refuses paired files;
  `verify` checks them; `status` (with `--models` / `--engines`) and
  `show` report coverage of models and engine sources. `--patch`,
  `--dirty`, and `--copy` were cut to a future spec. The first real
  pairings were recorded on the owner's archive (2026-12-11).
- PR #92: an archived source's `HEAD` follows the upstream default
  branch, so `git log` works inside it; `docs/cli.md` gains "Using an
  archived source".
- 0032 Migrate keeps local derivatives (PR #91): an artifact with
  `source_repo: null` and a hand-written `local_derivative: true` stays
  with its record instead of refusing the whole `migrate`, and an
  already-converted archive whose marker still said 1 can now have it
  raised to 2 by an empty in-place `migrate` (the `sources add` hint
  was a dead end). A flagged artifact that also has a `source_repo`
  refuses; `pull` never adopts a flagged entry. Running it on the
  owner's archive is owed.
- 0031 Engine sources (PR #90, v0.2.0): a `sources` command group
  keeps an engine's source repos as plain bare git repos under
  `sources/`. `add` / `sync` fetch every branch and tag over anonymous
  HTTPS and never prune; `pin` keeps an exact commit at
  `refs/llm-preserver/pinned/<sha>` and follows its HTTPS submodules,
  listing the rest with reasons; `list` reads locally; `verify` runs
  `git fsck` and checks every pin. Marker 3 with `min_reader_version`
  2 splits the read gate from the write gate. Agent-first per ADR 0005
  (`--json` envelope, `--plan`, no prompts). Plain git only: LFS, wiki,
  and release assets deferred. Live run on a network-share archive
  still owed.
- 0030 Xet integrity fallback (issue #85, PR #86): a large pull
  to a CIFS archive got a different wrong SHA-256 from Xet on each
  attempt at one 12.5 GB shard, and the hash gate kept both out. Now
  `hf-xet` is a direct dependency (`>=1.8.2,<1.9`, locked 1.8.2) and the
  README install exports `uv.lock` as constraints, so a tool install
  runs the locked clients (a control install drifted 17 packages).
  Every transferring pull logs the client versions; each newly fetched
  file records `transport` and `client_versions` (record schema v6).
  The transport is `client-default`, never `xet`, because the client
  picks Xet inside the call and nothing public reveals it; `http` when
  the tool forced plain HTTP; `http-fallback` for a retried file;
  `unknown` for bytes from an earlier process. A mismatch on the
  default path, or in bytes reused from staging or the local cache on
  any pull, is discarded and re-fetched once over plain HTTP with
  `force_download=True` (without it the client copies the same corrupt
  cache file back). Over 50 GB there is no plain-HTTP path, so the stop
  says the fallback is unavailable. Review round found the compatibility
  workflow running neither new contract file (missing `\`, pinned by a
  substring check), a dropped link on the retry escaping as a traceback,
  and an exit-2 message claiming `hf-xet` was missing when it was not.
  24 guard mutations, all killed. 2,786 tests. Owed: a live pull to the
  CIFS archive.

- 0029 capped pulls defer over-limit files (PR #81): a capped pull
  no longer refuses when its selection holds files over the client's
  50 GB plain-HTTP limit. It leaves them out, warns before any transfer
  (one `WARNING` line per file), archives the rest at the cap, exits 0,
  and ends with a capped re-run plus the same pull without the cap
  (`env -u LLM_PRESERVER_MAX_RATE`, pinned to the archived commit) to
  run later. Same shape, so the deferred files land in the same
  artifact and staged capped bytes are reused, not cleared; pinned, so
  an upstream re-upload cannot dead-end it. Staging is kept only while
  it holds a complete staged deferred file (a regression against
  `main` otherwise). A selection left with only docs still refuses
  (exit 2) and prints that one uncapped command. Live trigger:
  `alesha-pro/Hy4-flash-Uncensored-GGUF`, 4 shards (245.9 GiB) over the
  limit beside 31 small files. Two review rounds reshaped it. 42 guard
  mutations, all killed. 2,648 tests. Owed: live `--plan` and a capped
  pull on that repo.

- 0028 pull --max-rate (PR #80): `pull --max-rate 20M` (or
  `LLM_PRESERVER_MAX_RATE`) caps a pull's download rate so it does not
  take a shared link for hours; `discover` passes it through and every
  composed command carries it. The Xet client has no bandwidth setting
  (checked against xet-core at v1.6.0 and main), so a capped download
  takes the plain HTTP path and paces the client's per-chunk
  `update_transfer` with a token bucket that earns no idle credit.
  Reads are about 100 ms of the cap: the review round measured
  11.7x-the-cap bursts at one-second reads. Caps under `64K` are
  refused. A capped pull that would download a file over the client's
  50 GB plain-HTTP limit is refused before any transfer, printing an
  uncapped command for that file (always `env -u
  LLM_PRESERVER_MAX_RATE`) and the capped command for the rest.
  Uncapped pulls are byte-identical. Live: 84 MiB Xet file at
  `--max-rate 5M` averaged 4.1 MiB/s over HTTP; uncapped 18.0 MiB/s over
  Xet. 2,560 tests. Owed: a capped pull of a real model on a shared link.

- 0027 replace changed files (PR #79): `pull --replace PATTERN` replaces a
  changed upstream file that is not a weight (a chat template, a
  generation or tokenizer config). Before this, the payload-immutability
  stop could only be cleared by deleting the archived file by hand.
  Live trigger: `tencent/Hy4-flash`'s `chat_template.jinja` (17250 →
  17235 bytes, no hub hash). The archived copy is **kept**, renamed to
  `<name>.superseded-YYYY-MM-DD`, locked, and recorded as a superseded
  `FileEntry` (record schema v5). `--refresh-docs` now keeps the old copy
  the same way. Weights are never replaced: the weight list was widened
  to ONNX, Keras, Flax, `.ckpt` and `.ot`, and weights are checked
  before docs (`README.bin` can no longer be refreshed). The stop prints
  the exact `--replace` command, glob-escaped, which also replays any
  `--replace` / `--refresh-docs` the run already had. A crash at any
  step is finished by re-running the same command. `show` gains
  a per-file Revision column. The review round added three things:
  - a second weight-list widening, including split GGUF/safetensors
    shapes;
  - an interrupted pull whose file upstream moved again keeps both
    versions;
  - a name too long for a dated copy gets a plain stop that names
    `remove`.

  Every test was proven red first, on a clean copy or by mutation.
  2,286 tests. Live check on a real archive still owed.

- 0026 pull progress: opt-in `pull --progress` (and `discover
  --progress`) prints one plain-text line every 30 s while bytes move
  (done of total, network rate, time left, the file in flight, or the
  hash's progress) and a summary that separates bytes received from
  bytes archived and names files reused from staging, copied from the
  local HF cache, or adopted. Measured through `hf_hub_download`'s
  `tqdm_class` (a Xet partial file sits at 0 bytes, so size sampling
  cannot work); without the flag every call and every output byte is
  unchanged. Offline contract tests at the 1.26.0 floor and the lock,
  plus a weekly live Xet canary. Live-verified over Xet and plain HTTP
  on a 3.3 GiB file. Groundwork shipped in PR #73. 2,035 tests.
  (spec 0026, PR #74)

- 0025 same-repo pull guard: a pull claims its repo with an `O_EXCL`
  marker at `.staging/<owner>/<repo>/.llm-preserver-pull.json` before
  planning reads the record, and a second pull of the same repo — from
  this machine or another — is refused at exit 3 naming the holder.
  Pulls of different repos stay parallel. A same-host marker with a dead
  pid is cleared automatically; another host's waits for a human `rm`.
  SIGTERM / SIGHUP unwind like Ctrl-C (exit 143 / 129) and release the
  claim; `nohup` stays honored. Live-verified from two SMB clients on
  one share. 1,835 tests. (spec 0025, PR #60)

- 0024 Hugging Face revision support: `pull --revision` takes a branch,
  tag, or full commit SHA and resolves it to the hub's immutable 40-hex
  commit in the one metadata call. The inventory, every download, both
  record pin levels, and every composed resume/plan/doc-refresh command
  use that commit, never the branch name. `--plan` and real pulls print
  `revision: <ref> resolves to commit <sha>`. A `--revision` pull into an
  artifact recorded at a different commit is refused at exit 5 rather
  than merging two trees. `--revision ..` and `.` are refused at exit 2.
  No schema change; omitting the flag is byte-identical. Trigger:
  `turboderp/GLM-5.3-Flash-exl3`, whose `main` holds only calibration
  files. 1,727 tests. (spec 0024, PR #59)

- 0023 archive status in file listings (PR #44): directory/shard
  coverage and per-file metadata observations appear in the `pull` and
  `discover` file picker, including partial, missing, changed, and
  unavailable evidence, from records and file metadata only (no
  hashing, no extra Hub calls). An unconverted archive shows every file
  unavailable, and `discover`'s pre-existing exit-1 crash on pull's
  conversion gate now exits 2. 1,634 tests.

- 0022 Hugging Face client compatibility: the supported range is now
  `huggingface-hub>=1.26.0,<2`, where 1.26.0 is the security floor for the
  `local_dir` path-containment fix and 2.x remains an explicit future
  qualification. The reproducible lock selects 1.32.0 and moves transitive
  `anyio` past its known advisories. Real-client adapter tests cover metadata,
  downloads, discovery, lazy failures, exception symbols, and logging; a
  weekly/manual least-privilege workflow exercises the 1.26.0 floor and newest
  1.x client, then runs a credential-free public GPT-2 metadata/discovery and
  665-byte pinned-download canary from ephemeral storage. Local evidence:
  floor and latest offline suites each passed 64 tests, both live canaries
  passed, the full suite passed 1,528 tests with only the two opt-in canaries
  skipped, and `pip-audit` reported no known vulnerabilities for the locked or
  supported-floor environment. (spec 0022, PR #40)

- 0021 quit at pull prompts: `q = quit` now works at the file listing
  frame that *fits* the screen, and a human's decline is exit 0 rather
  than a fault. Live trigger: a `discover 'minimax h3'` walk whose
  first three prompts each advertised `q = quit` and whose fourth read
  a typed `q` as a glob, answering with a no-match wall. The fits path
  never offered or honored `q` — spec 0018's "offered keys only" rule
  holding literally, and documented as such in `docs/cli.md`. The rule
  survives; `q` was the wrong key to apply it to, because unlike
  `m`/`b`/`s` it is taught by every stage of the walk, not by the
  listing alone. One rule now covers the flow: a human who declines or
  quits at a pull prompt gets a plain `nothing pulled: …` line on
  stdout and exit 0 — `q`, `n` at either confirmation, and Ctrl-D at
  any of them on a terminal. `PullDeclined` deliberately sits outside
  the `PullError` hierarchy so `exit_for_pull_error` cannot reach it.
  Absorbed the queued EOF item above: the same Ctrl-D with no
  interactive stdin stays the scripted fault (exit 2, naming
  `--include` / `--whole-repo`), replacing an undocumented exit 1.
  Found while implementing, not by a test: click writes a prompt with
  no trailing newline and emits none on EOF, so the decline line landed
  *on* the prompt — true on a real terminal, fixed with an explicit
  newline in both abort handlers. `prompts.py` crossed the 300-line cap
  and split: `confirmations.py` took the y/N seam, `chrome_lines` moved
  into `listing/frame.py` (which already owns what surrounds the rows),
  and a duplicated `PATTERN_PROMPT` literal collapsed onto its own
  renderer. Live-verified on a real pty against the real hub
  (`gpustack/bge-m3-GGUF`): key line present, `q` and Ctrl-D exit 0,
  piped `q` still a pattern at exit 2, scripted EOF now 2 instead of 1.
  1513 tests. (spec 0021, PR #39)

- 0020 planning-stop recovery command: a planning stop that names
  `--refresh-docs` as the way out now prints the exact `pull` command
  that takes it, on stderr under the error. Live trigger: a
  `discover 'deepseek v4 flash'` walk — search, tree, pick-files,
  patterns `*dspark*,*UD-Q4*,*UD-Q8*` — ended on "re-run with
  --refresh-docs" with nowhere to put the flag. `--refresh-docs` is a
  `pull` flag; `discover` has neither the flag nor a history entry to
  append it to, and the pull's shape existed only in scrollback. Cause
  was sequencing, not a missing feature: `compose_resume_hint` already
  built that line, but it is wired to `pull_model`'s
  `on_transfer_start` seam and the stop raises inside `prepare_pull`,
  one step earlier. Fix: `PullDocRefreshError(PullIntegrityError)` as a
  typed carrier (the `PullInvalidIdError` precedent), a
  `compose_doc_refresh_hint` wrapper over the extracted
  `_compose_pull_command` with `--refresh-docs` pinned on and no
  parameter to turn it off, and one `isinstance` branch beside the
  existing Ollama-hint branch. Dispatch keys on the type, never on the
  message text — pinned by a guard that feeds a plain
  `PullIntegrityError` whose *message* contains the literal
  `--refresh-docs` and asserts no line prints, which is the test that
  fails if anyone re-implements this as a substring check (spec 0017's
  lesson). Absorbs the queued "planning errors should name the model
  directory" item. Prints on every pull that hits the stop, including
  a fully typed one — deliberately unlike the 0007 hint, because what
  history lacks here is the flag, not the shape. 1343 tests.
- 0019 pull staging cleanup (PR #33): a pull that archived every byte
  could still report failure. The staging delete sat *inside* the `try`
  whose `except OSError` raises `PullEnvError` (exit 3), and it runs
  after `write_manifest` and `save_record` — so a cleanup that could
  not finish inverted the tool's central promise, telling the human
  their pull failed when the bytes, hashes, record, and manifest all
  landed. Live trigger: a 160 GiB `Qwen/Qwen3-Coder-Next` snapshot ran
  23:32→04:58, archived all 40 shards, then left 42 files (2.4 KiB of
  pure `.lock`/`.metadata` bookkeeping) in `.staging/`. Root cause
  confirmed from the host's kernel log, not inferred: a `DarkWake from
  Deep Idle` at 04:42 dropped the SMB session twice, and the reconnect
  could not reopen the **durable handle on
  `model-00026-of-00040.safetensors.lock`** — the exact file the
  residue starts at. macOS smbfs renames a still-open file to a hidden
  placeholder instead of unlinking it, so the parent `rmdir` answers
  `ENOTEMPTY`; reproduced 10/10 clean vs. failing-with-one-open-fd on
  the live share. Fix: cleanup moves outside the try (warn once naming
  the leaf and errno, saying the archive is *complete*, exit 0).
  Emptied creator dirs go by `Path.rmdir` (never `rmtree`), so a
  sibling model's staging is structurally safe, and only a pull that
  actually downloaded something deletes a leaf — both mutation-proved.
  **The drafted second half was cut at review**: the spec 0014 no-op
  path was going to clear a leaf holding nothing but `.cache/`
  bookkeeping, making residue self-healing. The adversarial round
  killed it with a reproduction — huggingface_hub writes its
  `.cache/huggingface/` scaffolding *before* its first network call,
  so a **running** pull's leaf is indistinguishable from dead residue,
  and a second pull in another terminal deleted the live leaf and
  killed the first pull with the very exit 3 this spec removes. Three
  findings compounded it: a hub repo can ship its own `.cache/`
  directory (the tool archives `gguf/.cache/params.json`); the
  `.incomplete` protection is largely vestigial in huggingface_hub
  1.24.0, which unlinks partials in a `finally` and never resumes; and
  the recovery needed the hub, so an offline re-pull could not clear a
  repo that is by definition already archived. Residue now stays until
  a human deletes it, and the warning and docs say so instead of
  promising a self-heal. Cutting the guard also removed the only two
  external-authority constants, so nothing shipped depends on hf's
  local-dir layout. `verify --staging` deliberately unchanged — spec
  0012's whole-leaf counting exists so a mid-download `.incomplete`
  cannot hide. New `staging_cleanup.py` is where *pull* deletes inside
  `.staging/` (`remove` keeps its own path); `model_scan.py` stays
  read-only. 1327 tests.

- 0018 pull file listing window (PR #31): the interactive file listing
  pages instead of walling. Live trigger — `discover 'kimi k3'` →
  `1 = pick files` printed 171 rows into a 24-line terminal, one stage
  after discover's own windowed frames, which spec 0015 had fixed while
  naming this listing out of scope. Windowing alone was the wrong
  answer: the stage prompts for a *glob*, and what decides the glob is
  which quant directories exist, so an overflowing listing opens on a
  directory roll-up (171 rows → 14) with every file one `f` away, paged
  `m`/`b`, `s` back to the roll-up keeping your place. Piped runs and
  repos that fit are byte-identical to before. Groups sit in hub order
  at their first member's slot, counts and sizes are exact sums, no
  kind note is inferred for a directory, and an unreported size makes
  the header say `at least` — the abandoned spec that previously held
  this number died of grouping that suppressed facts, and none of that
  recurs. Carried by two neutral refactors: `cli/window.py` (moved up a
  package, `is_interactive` public) and `text_window.py`, which now
  owns the single physical-line rule with `fit_rows` as its adapter.
  Review round found the headline criterion failing at 42-43 columns —
  the frame was sized against `footer_line(1, …)`, the narrowest first
  index, so the real footer wrapped and frames hit 25 rows on a 24-row
  screen; the test could not catch it because it was hardwired to 80
  columns. 1287 tests.

- 0017 per-repo model directories (PR #27): `models/<owner>/<repo>`
  mirrors the hub repo id verbatim, replacing ADR 0001's
  canonical-model grouping — so a pull's destination is a pure function
  of the id you type, with no inference, no grouping prompt and no
  metadata call. Lineage moved into the record (`base_model` plus who
  claimed it) where `status` groups by it, `show` reads it both ways
  and `MODEL-RECORD.md` says it in prose. `migrate` converts an archive
  in place or into a scoped `--to` copy, re-downloading and re-hashing
  nothing because paths *inside* an artifact do not change; `verify`
  reports a breach as `unmigrated` appended to the fixity word, drift
  still outranking layout in the exit code. Converted the live archive:
  11 directories, 682.6 GiB, in seconds — verified 33/33 complete, no
  payload lost or double-counted, zero empty directories, every
  manifest correct, and criterion 18 closed by serving bge-m3 through a
  regenerated view store. Thirteen defects surfaced: seven from live
  use (nested removals, EPERM on `uchg` payload in `migrate` and again
  in `remove`, a record understating its schema, metadata flags dropped
  on a no-op pull, a `discover` frame overrun, and a silent manifest
  rewrite), six from the review round. 1086 tests.

- 0015 discover paging windows + stable pick numbers (PR #25): both
  listings now render one terminal-sized window instead of reprinting
  the whole accumulated list on every `m`, and rows are numbered once
  as they arrive so a number permanently names a repo. The live-use
  trigger was scroll pain under `screen`; the bug underneath it was
  worse — the tree re-sorted children by relation each loop, so a new
  quantized page displaced already-numbered finetune rows and **60 of
  80 numbers named a different repo after one `m`**, silently. `b`
  steps back a page with no network call; fetching is decoupled from
  display (one page feeds several windows, buffer tops up before a
  window underfills) with 0006's per-relation granularity untouched.
  Sizing counts *physical* lines — real hub ids wrap at 80 columns, so
  a logical-line budget promised one screen and delivered two. Review
  round (three reviewers, converging) caught the footer advertising
  numbers the prompt refused, runt one-row frames, and a
  detached-stdout traceback. 857 tests.
- 0014 skip confirmations on a nothing-to-do pull (PR #23): a re-pull
  whose whole selection is already archived under a *user-chosen*
  home (the typed repo id, or `--model`) asks no questions — the plan
  runs first, and with nothing to download or adopt, y and N reach
  the same no-op. Final line says "already archived ... nothing new
  to pull"; non-interactive complete re-pulls exit 0 (were 2), so
  scripted re-pulls are idempotent. A hub-derived home (declared
  base_model) still confirms before naming any directory — the 0006
  invariant, upheld after a review PoC showed a hostile base_model
  plus a name+size-matched hashless file could steal a silent
  "already archived" exit 0. Riders: adapter-config advisory fetch
  requires a declared size; `pull_metadata.py` split off.
- 0013 Ollama match (PR #22): `discover --match-ollama <name[:tag]>`
  states byte-identity facts between a locally-run Ollama model and
  hub GGUFs — local manifest digest (read-only, fixed-order store
  probe, disclosed) against per-file LFS SHA256s from the existing
  seam, candidates in hub order, matches in a footer whose last line
  is the exact pasteable `pull --include` command plus the repo's hub
  facts for provenance picking. `--search` and `--limit` (max 500)
  are the levers; no ranking, no auto-pull. Plus the 0011 deferral:
  Ollama-shaped ids pasted into `pull` get the recovery command
  appended to the clean invalid-id error. Live-verified on the real
  store/hub (bge-m3: one match at depth 20, six identical at 500);
  four live-use adjudications shaped the output.
- 0002 runtime views, phase 1 (PR #20): the `views` command — a
  record-driven eligibility scan (GGUF + recorded SHA256s, every skip
  reasoned) and an Ollama adapter that seeds a disposable external
  store: blob symlinks named by recorded digests plus tool-synthesized
  manifests/config blobs, so archived models `ollama list` and serve
  in place with zero payload copied (`OLLAMA_MODELS=<dest>
  OLLAMA_NOPRUNE=1`). The drafted seed-and-delegate design died on its
  gating live test — ollama 0.32.0 `create` rewrites GGUF layers into
  a new full-size blob — and the spec's synthesized-manifest fallback
  was implemented and live-verified end to end (12 KB store over a
  1.15 GB model, real embeddings served through the symlink). Review
  round PoC-confirmed and fixed: forged/foreign view markers granting
  rmtree rights, a marker-symlink archive write, lexical prune
  containment, relative-archive-path dangling links, unquoted paste
  commands. 636 tests.
- 0012 staging-leftover detection (PR #18): `verify --staging` — a
  hash-free scan of `.staging/<creator>/<model>/` that surfaces
  abandoned downloads an interrupted pull left behind (partial bytes,
  no record) which the record-based audit is structurally blind to.
  Deep view via the flag, plus a one-line informational footer on
  plain/`--quick` verify; always read-only, resolution via `pull`
  (resume) or `remove` (discard). Counts the whole staging leaf, hf
  `.cache/` bookkeeping included, to surface all incidental space and
  let the human decide. Live-use trigger + validation, 2026-07-19: found
  four genuinely abandoned pulls on a real archive (none archived per
  `status`). Adversarial review caught two traceback-on-unreadable-
  `.staging/` bugs, both fixed + regression-tested. 595 tests.
- 0011 clean error on invalid repo id (PR #15): a bad Hugging Face
  repo id — the common case is an Ollama `name:tag` pasted into `pull`
  (`qwen3-vl:30b-a3b-instruct`) — now prints a clean one-line error and
  exits 2 instead of a rich Traceback. `HFValidationError` (a
  `ValueError` subclass) was escaping the hub seam's `MAPPED_EXCEPTIONS`
  unmapped; it now maps to `PullUserError`, deferring the validity
  verdict to the library's own validator so no valid id is
  over-rejected. Live-use trigger, 2026-07-15. Error tests split into
  `test_cli_pull_errors.py` for the 300-line cap.
- 0010 managed remove (PR #14): the `remove` command — whole-model
  and `--include` pattern-scoped deletion, the archive's one
  sanctioned delete path (record + files + `.staging` kept
  consistent). Preview-then-confirm, `--yes` skips the question not
  the disclosure, a non-interactive run without `--yes` refuses,
  crash-safe by deleting the source of truth first, Ctrl-C reprints
  the re-run command. Prep landed first: `records.py` → `records/`
  package and the tool-owned-filename reservation. Review round
  PoC-confirmed and fixed three symlink-escape vectors on a copied
  archive plus a pattern-mode record/disk mismatch; `remove.py` split
  into a `remove/` package. 562 tests. Deferred to smaller items:
  artifact/`--format` pruning, retire/tombstone mode.
- 0001 archive init + records, 0003 selective pull, 0004 full
  snapshot (`pull --whole-repo`, shipped as `--all` and renamed by
  0005). The core loop works end to end and is live-verified: init →
  pull quants and masters → status/show.
- 0005 companion advisories + `pull --plan` (merged 2026-07-13,
  rebase-merge): archive-aware advisory rules (companions, shard
  sets, adapter base, full-precision master, `--model` grouping
  mismatch as a highlighted warning), the `--plan` dry run,
  `--all` → `--whole-repo`, size confirmation + disk preflight on
  every pull mode. Live-verified against real Qwen3.6 repos,
  including the copy-pasted `--model` footgun it now catches.
- 0006 guided discovery (merged 2026-07-13, PR #7, rebase-merge):
  the `discover` command — hub search passed through verbatim →
  model-tree navigation (ancestry ladder, breadcrumb, stable `0`
  pull key, archive-mode choice) → the unmodified pull flow, with
  declared base models rename-resolved (one disclosed light call)
  so records carry current ids. Hub seam extended (search/children/
  summary) and `hub.py` split into a package. Fifteen live-use
  adjudications from manual testing shaped the UX; the full record
  is in the spec.
- 0007 resume-command hint (merged 2026-07-13, PR #9, rebase-merge):
  interactively shaped pulls (discover handoff, interactive file
  listing) print the exact direct `pull` command after the
  confirmations — absolute archive path, quoted `--include`
  patterns, the confirmed grouping replayed as `--model` — and
  Ctrl-C during *any* transfer reprints it as the final line (exit
  130). Hub repo ids validate before entering the pasteable line;
  `pull_exec.py` split into a package. Live-verified twice,
  including the interrupt-a-resumed-pull case that flipped the
  Ctrl-C print to unconditional. README now documents
  `uv tool install --editable .` (the hint assumes the CLI is on
  PATH).
- 0009 verify (shipped 2026-07-13, PR #12): the whole-archive fixity
  audit — complete (files present) vs valid (SHA256s intact), with
  existence → size → hash fail-fast ordering, `--quick` (structural
  check in seconds, never claims valid), `--model` scoping with
  unknown-id self-correction, and the exit-code cron contract
  (0/1/2/5/130; unhashed/unrecorded are informational). Full runs
  atomically regenerate `manifest-sha256.txt` from the on-disk
  record bytes so `sha256sum -c` passes with coreutils alone. Live
  progress on a TTY only (checking line per model, in-place byte
  counter per hash); cron output byte-identical to progress-free.
  Security round: symlinked/escaping recorded paths refused as
  drift; sidecar tmp write is O_EXCL. A read-only-mounted archive
  verifies with a warning instead of crashing.
- 0008 `--hf-logging` (shipped 2026-07-13, PR #11): vendor-telemetry
  passthrough on `pull` and `discover` — `RUST_LOG=info` set at
  command startup only when unset (an inherited filter wins, with a
  notice naming it), `huggingface_hub` raised to exactly info (debug
  unreachable by any flag), no self-identification to the hub. One
  activation line because healthy transfers are provably silent at
  info; the 0007 resume hint replays the flag. A tripwire test pins
  `hf_xet`'s lazy import — the ordering the whole flag rests on.

## Smaller items (from live use)

- [ ] **Reserved Windows names** (found 2026-12-13 by spec 0038's live
  check, which hit it with the stored-aux directory, now
  `recipe/auxiliary/`): an archive on an SMB share lists `con`, `prn`,
  `aux`, `nul`, `com1`-`com9`, `lpt1`-`lpt9` (any extension) under a
  mangled short name, so `verify`'s walk calls such a path unrecorded
  (drift, exit 5, inside a produced version). `admit` refuses them in
  every owner-chosen path since 0.5.1 (`--store-aux`, `--config`,
  `--output` segments, the produced NAME;
  `reserved_names.is_windows_reserved`). Still open, all hub-derived:
  `owner/repo` directories and pulled file names; and license copies into a version,
  whose `<owner>--<repo>/<record path>` comes from the hub (refuse, skip,
  or flatten?). Characters Windows forbids are not affected on a CIFS
  mount with `mapposix`, which remaps them.

- [ ] **Pull's doc selection misses `LICENSE-MODEL`-style names** (spec
  0038 review round 1). Spec 0038 widened only `admit`'s license
  copying to a license stem followed by `-` or `_` (`LICENSE-MODEL`,
  `LICENSE_GEMMA`, `NOTICE-THIRD-PARTY.md`). `selection.is_doc_file`
  still takes an exact stem, so a repo whose only license file is
  `LICENSE-MODEL` is pulled without it unless an include pattern names
  it. Widening pull changes what every pull fetches; decide it on its
  own.
- [ ] **A `LICENSES/` folder of SPDX-named files is not copied by
  `admit`** (spec 0038 review round 2). The base names
  (`Apache-2.0.txt`, `MIT.txt`) carry no license stem, so
  `is_license_file` skips them; the "no license file" note then fires.
- [ ] **Owner license for a produced version** (ADR 0006 rule 6,
  deferred by spec 0038): "the owner may add a license of their own"
  to a derivative. Candidate: a `--license FILE` flag on `admit`,
  copied beside the input license files. Settle the identity question
  first: does adding or changing an owner license make a new version
  (in the recipe identity), or is it bookkeeping like the copied
  license files (left out of it)? No admission has needed one yet.
- [ ] **Acknowledge a deliberate shard gap** (issue #108; deferred from
  spec 0041 on 2026-12-18, when one archived set would have used it).
  Sketch: `gap add MODEL_ID --set NAME --reason replaced|not-needed
  [--replaced-by OWNER/REPO/PATH] [--pairing ID] [--note TEXT]` and `gap
  remove`, agent-first (ADR 0005). The tool fills in the missing shards; the
  reason lives on the artifact in the model record, each replacement pinned
  by SHA-256. It covers exactly the shards it names, and reads as out of date
  when a replacement is gone. Match it by missing file name, not set name:
  an unreadable index changes the set's name.
- [ ] **`show` has no `--json`** (first real pairings, 2026-12-11): an
  agent recording a 40-file pairing had to parse `show`'s Markdown file
  table to list the record's paths and hashes. ADR 0005 asks every
  command for one `--json` envelope; `show` predates it.
- [ ] **`pair add` with many files** (same run): a 40-file EXL3 pairing
  took 40 `--file PATH:ROLE` flags. Candidate: `--files-from FILE`, one
  `PATH:ROLE` per line, checked exactly like `--file`.
- [ ] **Consolidate source packs** (spec 0034 non-goal): with
  `fetch.unpackLimit=1` every fetch that brings objects adds one pack,
  and the tool never repacks. Only if the pack count proves to slow
  `status` or git: `git repack -a -d --keep-unreachable` (or
  `--geometric`) under the repo claim, never dropping an object.

- [ ] **No way to mark a pairing superseded** (real pairings,
  2026-12-11): pairings are immutable, so a corrected record is a new
  `-N` beside the old one, and the old one keeps its wrong note with
  nothing pointing at the replacement. Candidate: an optional
  `--supersedes ID` on `pair add`, with `show` and `status` reading the
  link from the newer record (never rewriting the older one).
- [ ] **A copied `model-record.json` looks like a model file** (same
  run): a host's model directory can hold a copy of the archive's
  record file, and a file-matching script then offers it as a pairing
  file (`pair add` refused it at exit 2, as it should). Document that
  matching should use only payload paths, or have `pair add` name the
  record file in its refusal.
- [ ] **A tested engine is not in the archive** (first real `pair
  test`, 2026-12-12): a route that starts its engine from a container
  image (2 of the owner's 25 pairings) cannot be tested as launched,
  since the sandbox hides the container daemon, so the test runs a copy
  taken out of the image (`docs/cli.md`, "Engines that run from a
  container image"). For every pairing, the binary a test ran is kept
  nowhere in the archive: a re-run from the archive alone means
  rebuilding the engine from the archived source at the pinned commit
  (ADR 0004's boundary: engines are kept as source, and binaries and
  container images are out of scope). ADR 0006 produced artifacts do
  not cover this: they admit models made from archived model inputs,
  not engine builds. Archiving engine builds would need a new ADR.
- [ ] **`pull --replace` of a paired file** (spec 0033, 2026-12-11):
  the old bytes survive as a superseded copy, which keeps the pairing
  verifiable, but nothing tells the user the replace moved a paired
  path. Decide whether `pull --replace` should warn or refuse.
- [ ] **Pairing patches and copied files** (`--patch`, `--dirty`,
  `--copy`; cut from spec 0033, 2026-12-11): record a build from
  hand-edited engine source, and store chat templates beside the
  launch line. Not needed until a real pairing proves it needed. A
  partial implementation (git apply check on a bare repo with a temp
  index, binary-hunk decoding) was written and dropped; the spec's
  history has the design.
- [ ] **`discover` should say when a repo keeps models on other
  branches** (queued from spec 0024, 2026-10-20). Discover's handoff
  pulls the default branch, which for `turboderp/GLM-5.3-Flash-exl3`
  is calibration material while the model sits on `4.05bpw` and
  similar branches. A notice when the picked repo has non-default
  branches (one `list_repo_refs` call, disclosed) would surface this
  at the moment the human chooses. Paired candidate: a way to list a
  repo's branches and tags from the CLI, so `pull --revision` does not
  need a browser.
- [ ] **Validate the hub's commit hash on the default-branch path too**
  (Hardening, queued from spec 0024). `HubClient.repo_info` refuses a
  non-40-hex SHA only when `--revision` was passed, to keep the
  no-revision path byte-identical. Today a malformed SHA on the default
  path would fail only at record save, after the download.

- [ ] **Long errors need a house style** (measured in live use,
  2026-08-17, on the first real spec 0020 stop): the doc-refresh
  integrity error renders **387 characters — five wrapped rows at 80
  columns** — and the recovery command below it takes three more, so a
  stop the human is meant to read and act on arrives as an
  eight-row wall. Spec 0020 itself added 124 of those characters (68
  naming the model directory, 56 expanding the way-out wording); both
  were correct review findings that bought accuracy with legibility.
  The fix is a labeled multi-line block — subject line, then indented
  `in:` / `recorded:` / `hub:` rows — and it is a decision for **every**
  long error in the tool (`verify`, `remove`, and `migrate` all carry
  messages in this range), not a patch to one string. Deliberately not
  improvised inside spec 0020: breaking just the recovery line onto its
  own row buys one row, breaks the byte-exact tests, and makes it
  render differently from spec 0007's identically shaped resume hint —
  two near-identical features formatted two ways is worse than one
  long line. Needs a spec.
- [ ] **`verify --staging --clean`** (queued from spec 0019,
  2026-08-13): 0019 leaves cleanup residue on disk until a human
  deletes it, so `verify --staging` keeps listing a fully archived
  model. The automatic clear was designed and cut — see the 0019
  Shipped entry — because an implicit delete cannot tell a running
  pull's staging leaf from dead residue. An explicit, human-present
  verb can: the human is there, and it can refuse anything that is not
  provably disposable. Two decisions to make first, neither of them
  code: `verify` is read-only by design (specs 0009/0012), so this
  would be its first write; and the refusal test must not repeat the
  cut guard's mistakes — it needs pinned provenance for hf's layout
  constants (`AGENTS.md` → Python code conventions → External-reference
  provenance), a hermetic tripwire asserting against hf's own
  `get_local_download_paths` rather than a hand-built fixture, refusal
  on any unreadable subtree (`Path.rglob` swallows per-directory
  `OSError`, so an unreadable subtree silently reads as empty), and
  refusal on a symlinked creator dir (the spec 0010 escape).
- [ ] **A successful `--include` pull deletes another subset's staged
  bytes** (found by both reviewers on spec 0019, 2026-08-13;
  **pre-existing**, identical on `main`, not a regression). The
  successful-pull cleanup removes the whole staging leaf without
  asking what is in it, so a completed `--include '*Q4_K_M*'` pull
  discards a parked `*Q8_0*` download staged beside it — bytes
  `already_staged_bytes` would otherwise have counted as a resume head
  start. Reproduced both ways: `before: partial exists True |
  completed staged file exists True` → after the Q4 pull, both False.
  Deliberately left out of 0019, whose diff is one idea (a cleanup
  must not fail the pull it cleans up after). The fix is a
  disposability check on that path too, which is the same predicate
  `--clean` needs — worth doing together.
- [ ] **Hold off sleep for the duration of a long pull** (found while
  diagnosing spec 0019, 2026-08-12): the live trigger was not a flaky
  link but the host's own `DarkWake from Deep Idle` during a 5.5-hour
  overnight transfer, which dropped the SMB session twice. The payload
  survived only because the transfer client retried. A `caffeinate`
  -style assertion held for the transfer would remove a whole class of
  interrupted overnight pulls. It changes `pull`'s behavior and takes
  a platform-conditional API (`AGENTS.md` → Python code conventions →
  "Platform-conditional APIs" — reach it via `getattr`, and note Linux
  CI will not exercise it), so it wants its own spec.
- [ ] The every-weight decline (`pull_prepare.py:160` — now "nothing
  pulled: every-weight pull declined; narrow `--include` and re-run",
  and exit 0 since spec 0021, though the hint question is
  unchanged) names a flag the way
  the doc stop did, and is reachable from the same discover walk, but
  spec 0020 deliberately left it alone: the composed command would
  carry the *rejected* selection, so a paste-and-go line would be
  actively wrong — the whole point is that the selection needs
  narrowing first. Worth revisiting only if the line can say "narrow
  this" without becoming a footgun.

- [ ] `--json` on the read-only reporting commands (queued
  2026-07-13, from the 0009 wrap-up: exit codes serve cron, but an
  agent/script that wants the *details* would have to parse prose
  we never promised stable). One flag, one JSON document on stdout,
  human report unchanged without it; exit codes unchanged. In value
  order: `verify` first (serialize the existing `VerifyReport` /
  `ModelVerifyResult` dataclasses — thin layer, no new logic:
  per-model `{model_id, state, problems[], unhashed[],
  unrecorded[]}` plus totals), then `status` (inventory as data —
  also the natural carrier for the future capability report), then
  `pull --plan` (lets scripts gate a pull on fit/advisories before
  committing bytes — pairs with the examples cookbook's
  non-interactive recipes). `show --json` is nearly free (emit the
  on-disk record) but low value — the record file is already JSON;
  include it only for surface consistency. `discover` stays
  human-interactive by design — no JSON there.
  *Re-weighted 2026-12-06:* most real pulls are now run by an agent
  ("grab this model to the NAS and set it up"), so the agent is the
  primary consumer of this output, not cron. That adds the **`pull`
  result itself** to the list, ahead of `--plan`: what was archived,
  the model directory and record path, files reused vs fetched, and
  any follow-up command (spec 0029's deferred-file command, the 0020
  recovery line) as fields rather than prose an agent must scrape. A
  stop should also be readable as data (fault domain, exit code,
  message, recovery command). Reference point: the `hf` CLI (1.33.0)
  offers `--format human|agent|json|quiet` on every command; decide
  whether one `--json` flag is enough before copying that surface.
  *Decided 2026-12-10 (ADR 0005):* one `--json` flag, one envelope
  (`schema`, `ok`, `exit_code`, `fault_domain`, `message`, `data`,
  `next` with argv arrays). This retrofit adopts that shape. Spec
  0031 built it for `sources` (`src/llm_preserver/envelope.py`), so
  the retrofit reuses that module.
- [ ] **Ship an agent skill** (2026-12-06, same trigger as `--json`
  above). `hf` ships one (`hf skills add` / `hf --skills` prints a
  `SKILL.md` generated from its own CLI); llm-preserver ships none, so
  every agent learns the tool from `--help` and `docs/cli.md` prose.
  The skill should teach the agent-safe forms: `--plan` before any
  pull, `--include` + `--yes` + `--progress` for unattended runs,
  `--revision` for repos that keep quants on branches (spec 0024),
  what each exit
  code means and which ones need the human, and that deletion inside
  an archive goes through `remove`, never `rm`. Open questions: a
  checked-in file vs a `llm-preserver skills` command that generates
  it from the Typer app (hf's approach, which cannot drift from the
  CLI); if checked in, a test that every command and flag the skill
  names still exists. Keep it free of personal paths and hosts
  (public repo). Pairs with `--json`: the skill can tell the agent
  to read results as data instead of parsing text.
- [ ] Goal-definitive archiving (live-use 2026-07-13: "my goal was
  fine-tuning and I couldn't tell if I'd archived enough"). Two
  halves, both deterministic from existing data: (a) post-pull
  master *offer* in discover — when a quant pull completes and the
  full-precision master isn't archived, ask "also archive
  <master> (<size>) — needed for future fine-tuning? [y/N]" (human
  pick, never auto-add; turns the advisory into a decision point);
  (b) capability report in `status` derived from each record —
  runnable / re-quantizable (bf16+imatrix present) / fine-tunable
  (safetensors master present), with the exact missing pull named.
  The `docs/cli.md` "Archiving for a goal" table is the interim
  reference.
- [ ] File-kind dictionary in the listing (grew from the quant-label
  UX item; 0000 roadmap "Later"): annotate recognized quant labels
  (deterministic provenance-pinned table: bits/weight, quality tier,
  "common default" marker), tag bf16/f16 GGUFs as full-precision
  re-quantization sources, and/or `--quant` sugar. Companion-kind
  annotations (imatrix/mmproj/mtp, from the advisory rules table)
  shipped in the listing 2026-07-13 — this item is the rest of the
  dictionary. The human-readable half exists as
  [`docs/quant-names.md`](docs/quant-names.md) (2026-09-30, with sources);
  a listing annotation would draw its table from there. Live-use addition (2026-07-12): empty pattern input at
  the prompt errors (exit 2) instead of re-prompting. (The other
  2026-07-12 addition — human sizes in the listing — shipped
  2026-07-13.)
- [ ] Example-run cookbook (`docs/examples.md`): one worked pull per
  repo archetype — GGUF quant repo, original safetensors
  (`--whole-repo`),
  multimodal (weights + `mmproj`), sharded weights, adapter/LoRA,
  embedding/reranker, gated repo (`hf auth login`). Each example
  shows the current non-interactive form (`--include` + `--yes`, or
  `--whole-repo` + `--yes`; add `--base-model` only when asserting
  missing or stale lineage) so scripted/cron runs have a copy-paste
  recipe per model type.
  The `--plan` flag belongs in every recipe as the verify step.
- [ ] **Pirate Face transport/recovery adapter, deferred** (researched
  2026-09-23): consider exact-revision torrent retrieval only after
  Pirate Face publishes a stable public metadata/download contract
  ([current product description](https://pirateface.co/how-it-works)).
  Preserve Hugging Face as the origin authority for HF repos; Pirate
  Face may transport or witness bytes but must not make an unavailable
  HF freshness query read as current. Distinguish HF-confirmed LFS
  hashes from community-submitted checksums, require normal license
  evidence, and verify every downloaded byte locally. Its advertised
  drop-in `HF_ENDPOINT` and direct publishing are not live yet.
- [ ] `quantization` record field is never populated (artifact-level
  label extraction was never specced; per-file is likely the right
  shape now that one artifact can hold several quants).
- [ ] Artifact/format-level pruning as `remove` flags (deferred from
  spec 0010's whole-model + `--include` scope): a `--format` selector
  and, once the `quantization` field is populated per-file, `--quant`
  sugar over the same removal core. `--include 'hf-snapshot/*'` already
  expresses format removal today, so this is ergonomics, not a gap.
- [ ] Retire/tombstone mode for `remove` (deferred from 0010): delete
  payload but keep the record as archive history. Out until a live
  need shows up — 0010 read "remove/retire" as a single `remove`.
- [ ] Extend `render.clean_text`'s scrub beyond C0/C1 controls to
  Unicode bidi/format characters (U+202A–202E, U+2066–2069,
  zero-width set): hub-supplied text could visually reorder a
  rendered line (trojan-source-style display spoofing). Flagged by
  the 0007 security review as Low/theoretical; the resume hint
  itself is closed by repo-id validation, but every `clean_text`
  sink would benefit. Needs its own tests — the scrub is global
  output behavior.
