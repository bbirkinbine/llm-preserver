# 0031 — Engine Sources

**Status:** shipped (PR #90; live run on a network-share archive owed)
**Last updated:** 2026-12-10

## Goal

Keep a copy of each inference engine's source repo inside the archive,
so that if the upstream repo is deleted, made private, or force-pushed
past the commit that worked, the archive still holds what is needed to
rebuild it. This is follow-on 1 of
[ADR 0004](../adr/0004-engine-source-preservation.md), as amended
2026-12-10: the tool drives plain `git` and adds only what preservation
needs on top of it — no forge API, no re-implementation of GitHub or
`gh` features. Models are already covered by `pull` and `verify`; this
covers the engine half.

A `sources` command group declares repos, fetches them into bare repos
under `<archive>/sources/` without ever pruning, pins the exact commits
that matter so they survive upstream rewrites, and follows submodules
(llama.cpp needs ggml). `verify` proves all of it is still intact. The
spec also lays groundwork the later engine-source specs inherit: the
[ADR 0005](../adr/0005-agent-first-command-contract.md) result
envelope, the typed pinned reference of ADR 0004 rule 12, and the
archive marker bump from 2 to 3. Product direction:
[`0000-product.md`](0000-product.md).

## Success criteria

1. **`sources add <url> [ARCHIVE]`** declares an HTTPS git repo in
   `sources/sources.json` and fetches it into
   `sources/<git-host>/<owner>/<repo>.git` as a bare repo with every
   branch and tag. Re-running it is `ok: true` and reports that nothing
   changed (ADR 0005 rule 6). A URL with userinfo
   (`https://user:tok@...`) or a non-HTTPS scheme is refused at exit 2,
   and the refusal never echoes the URL's userinfo. `add` declares *and*
   fetches, so one command leaves the repo usable offline; `sync` is for
   later refreshes (decided 2026-12-10). Before writing anything (no
   marker bump, no directory), `add` checks that a usable `git` exists
   and runs a read-only `git ls-remote` against the URL; a typo, a 404,
   or an unreachable host fails there with nothing written (decided 2026-12-10, Checkpoint 1 review).
2. **`sources sync [ARCHIVE] [--url URL]...`** runs `git fetch` for
   every declared repo, or only those named by the repeatable `--url`
   (an undeclared URL is refused at exit 2). Fetches never prune and
   never touch the tool's own refs, which live under
   `refs/llm-preserver/`, outside `refs/heads/` and `refs/tags/`. The
   refspecs are only `+refs/heads/*:refs/heads/*` and
   `+refs/tags/*:refs/tags/*`, so no upstream branch or tag, in any
   letter case, can reach a pin, and an upstream tag named
   `llm-preserver` cannot collide with the tool's ref directory (decided 2026-12-10, Checkpoint 1 review).
   The result lists, per repo,
   each moved ref as `{ref, old, new}` (`old` null for a new ref),
   computed by comparing the refs before and after the fetch.
3. **`sources pin <url> <40-hex-sha> [ARCHIVE]`** creates
   `refs/llm-preserver/pinned/<sha>` for a commit already in the
   bare repo. It refuses an abbreviated SHA, a branch or tag name, and
   a commit not yet fetched, naming the `sync` that would fetch it in
   `next`. It then reads `.gitmodules` at that commit, adds and fetches
   every submodule repo it names (relative URLs resolved against the
   parent's URL), and pins each submodule commit in its own repo,
   recursively. A submodule commit that cannot be fetched is listed by
   path, URL, and SHA; the command exits non-zero and keeps every pin it
   did make. Submodule URLs that are not HTTPS (scp-style `git@`,
   `ssh`, `http`, `file`, `ext::`) and gitlinks with no `.gitmodules`
   entry are listed as unfetchable with the reason, never rewritten or
   fetched. Pinning an already-pinned commit re-walks the closure,
   fetches only what is missing, and is `ok: true` only when the
   closure is complete. SHAs are accepted in either case and stored
   lowercase. Pairings
   (spec 0032 (number later taken by spec 0032; pairings is now unnumbered, see TODO.md)) will call the same function. A standalone `pin` exists
   before pairings so pinning and submodule closure ship and are tested
   first, and so the owner can hold a known-good commit with no model
   attached (decided 2026-12-10; ADR 0004 otherwise creates pins only
   when a pairing is recorded).
4. **`sources list [ARCHIVE]`** reports each declared repo's URL, local
   path, last successful sync time (ISO-8601 UTC), on-disk size in
   bytes, and its pins with their submodule closures. It reads
   `sources.json` and the refs; it never contacts the network. It also
   lists any repo directory under `sources/` that `sources.json` does
   not declare (for example, left by an `add` interrupted mid-fetch),
   without deleting it (decided 2026-12-10, Checkpoint 1 review).
   **Argument order (decided 2026-12-10):** the archive path comes last
   on every `sources` command, as on every existing command, so the
   `LLM_PRESERVER_ARCHIVE` fallback works.
5. **Agent contract.** Every new command supports `--json` and then
   writes exactly one ADR 0005 envelope to stdout (`schema`, `ok`,
   `exit_code`, `fault_domain`, `message`, `data`, `next`), with
   progress and warnings on stderr as JSON lines. Exit codes are the
   same with and without the flag. Human text and JSON come from one
   result object. `add`, `sync`, and `pin` take `--plan`, which writes
   nothing and fetches no objects. No command prompts.
6. **Marker bump.** The archive marker goes from `schema_version` 2 to
   3 the first time a command writes `sources/`, never on `--plan`. A
   marker-2 archive with no `sources/` keeps working unchanged. `init`
   on a new archive writes 3.
6a. **Read and write gates split** (decided 2026-12-10). The marker
   gains an integer `min_reader_version`: the oldest archive schema a
   tool must understand to *read* this archive safely. Marker 3 writes
   `min_reader_version: 2`, because nothing a marker-2 reader looks at
   changes. A tool refuses to *write* (`pull`, `remove`, `migrate`,
   `sources add` / `sync` / `pin`) when `schema_version` is newer than
   it understands, and refuses to *read* (`status`, `show`, `verify`,
   `sources list`, `views`) only when `min_reader_version` is newer.
   `init` on an existing archive and `discover` (it pulls) are writes.
   `migrate` raises the marker only to the layout version, 2, and never
   lowers a marker (decided 2026-12-10), so migrating an old archive
   does not stamp marker 3 or lock out `v0.1.0`. Writing `sources/`
   into a marker-1 archive is refused at exit 1 with `migrate` in
   `next`. A full `verify` on an archive whose `schema_version` is newer
   than the tool skips rewriting the per-model manifest files and says
   so (decided 2026-12-10): a read must not write files in a format the
   tool may not know.
   A marker without the field is treated as
   `min_reader_version == schema_version` (today's behavior). Tools
   from 0031 on can therefore read a future marker-4 archive that keeps
   `min_reader_version` at 3 or below. Tools released before 0031,
   `v0.1.0` included, still refuse every command on marker 3; the
   `v0.1.0` tag is the reinstallable tool for a marker-2 archive.
   `views` counts as a read: it writes only under `LLM_PRESERVER_VIEWS`,
   outside the archive (`cli/views_cmd.py`).
7. **Versioned structures.** `sources.json` carries an integer
   `schema_version`; a newer value is reported as newer, never as
   corrupt (issue #69 precedent). A typed `Reference` model (ADR 0004
   rule 12: `ref_version`, `kind`, target id, pin, target
   `schema_version`) exists with the `commit` kind, and submodule
   closures in `sources.json` are stored as `commit` references. The
   `model-file`, `pairing`, and `produced` kinds are added by the specs
   that first use them.
8. **`verify` coverage.** For every declared source, `verify` checks
   that the bare repo passes `git fsck` and that every pin resolves to a
   commit object. Each failure names the repo and the pin, and any
   source failure makes `verify` exit 5. `--quick` skips `fsck` but
   still checks pins; `--repo` (one model) skips sources. An archive
   with sources and no models still runs the source checks. An archive
   with no `sources/` verifies exactly as it does today. `verify` also
   reports undeclared repo directories under `sources/` and any repo
   whose config fails the criterion 9 allowlist (decided 2026-12-10, Checkpoint 1 review).
9. **Safe `git`.** Every git subprocess gets an argv list (never a shell
   string), a timeout, `GIT_TERMINAL_PROMPT=0`, and no user or system
   config that could run hooks or helpers. Only proxy and CA variables
   (`HTTPS_PROXY`, `https_proxy`, `NO_PROXY`, `no_proxy`,
   `SSL_CERT_FILE`, `GIT_SSL_CAINFO`) pass through. Bare repos are
   created with `gc.auto=0` and `fetch.prune=false`, so the tool never
   triggers garbage collection or pruning. git's stderr is scrubbed of
   URL userinfo before it is relayed. Further hardening (decided 2026-12-10, Checkpoint 1 review):
   - `GIT_ALLOW_PROTOCOL` is set to the policy's protocols (`https`
     only in production), which overrides any `protocol.*` config.
   - `HOME` is set to a path that does not exist, so no `~/.netrc` or
     other home-directory credential reaches a fetch.
   - Before any git call on an existing bare repo, its `config` is
     checked against an allowlist of the keys the tool itself writes,
     and the repo is refused if `objects/info/alternates` exists. Any
     other key (for example `url.*.insteadOf`, `http.proxy`,
     `http.sslVerify`, `include.path`, `core.alternateRefsCommand`)
     means the repo was altered outside the tool: the command refuses
     at exit 5 (integrity) and names the key, never its value.
   - Network calls abort when the transfer stays below 1 KB/s for 5
     minutes (`http.lowSpeedLimit` / `http.lowSpeedTime`), under a
     24-hour hard cap, instead of a fixed total timeout, so a large
     repo on a slow link can still complete.
9a. **Layout and URLs.** A URL maps to `<host>/<owner>/<repo>` with the
   scheme and host lowercased and a trailing `.git` or `/` stripped. Any other path
   depth (GitLab subgroups), a port, a query, or a fragment is refused
   at exit 2, as is a URL that differs from a declared one only by case
   (case-insensitive filesystems see one directory). Each `sources.json`
   entry records `url`, `path`, `added_at`, `last_synced_at`, and its
   pins. `add` fetches first and writes the entry last, so an
   interrupted `add` is retried by the next `add`.
9b. **Exit codes and fault domains.** The envelope's `fault_domain` maps
   one-to-one onto the existing exit-code table. A missing or too-old
   `git`, or an unreachable host, is exit 3; a fetch that fails
   otherwise, or a partial submodule closure, is exit 4.
9c. **Concurrency** (decided 2026-12-10). A sync, add, or pin of one
   repo holds the existing spec 0025 claim (`pull_claim`) on that repo's
   directory, with messages that name the activity instead of saying
   "pull". Every read-modify-write of `sources.json` holds its own short
   claim, so concurrent `add`s of different repos cannot lose an entry.
   No claim lives under `.staging/`, where `verify --staging` would list
   it as an abandoned download. The `sources.json` claim is retried for
   up to about 5 seconds before refusing, because it is held only for
   milliseconds; if a sync's fetch succeeded but its timestamp write
   still fails, the result keeps the repo's `moved` list and reports
   the write failure separately (decided 2026-12-10, Checkpoint 1 review).
10. **Docs.** `docs/cli.md` gains a `sources` section: idempotency, the
    no-prune guarantee, pins and submodules, exit codes, the `--json`
    envelope, and a cron example for `sources sync`.
    `docs/data-structures.md` documents the `sources/` layout,
    `sources.json`, `Reference`, and the marker table (its "Read paths"
    diagram still says `schema_version ≤ 1`; fixed in the same pass).
    The README lists `sources`. `git` is documented as a prerequisite
    with a minimum version. The `migrate --to` docs note that it copies
    `models/` only, not `sources/`.
11. **Version.** The close-out commit bumps `pyproject.toml` (and
    `uv.lock`) to `0.2.0`, ready for the `v0.2.0` tag after merge.

## Non-goals

- **Forge features.** No GitHub API, no `gh`, no release assets, no
  issues or pull requests, no special wiki handling, no LFS. ADR 0004
  rule 3 (amended) defers these. A wiki is a separate git repo; anyone
  who wants it runs `sources add <repo>.wiki.git`.
- **Scheduling or watching upstream.** The tool fetches when it is run.
  A cron job or the owner's agent runs `sources sync` on whatever
  schedule it wants.
- **Keeping branch heads a force-push moved.** Only pinned commits are
  guaranteed. An unpinned commit that upstream rewrites away may be
  lost locally, which is acceptable because nothing depended on it.
- **Pairings, coverage marks, and the offline load test** (specs 0032
  and 0033 (number later taken by spec 0032; pairings is now unnumbered, see TODO.md)).
- **Removing a source or a pin.** There is no `sources remove` and no
  unpin. If one is ever needed, it gets its own spec held to the
  `remove` command's safety bar.
- **Tamper resistance against someone with write access to the
  archive** (decided 2026-12-10). This is a personal tool and the
  archive is trusted. The protections in criterion 9 guard against
  untrusted *upstream* data (servers, ref names, `.gitmodules`) and
  accidents, not against files planted inside `sources/`. The pass 1
  review's findings in that class (a planted `commondir`, symlinks
  inside a bare repo, a check-then-use race on the repo config, HTTP
  redirects to another https host) are in TODO.md's Hardening list.
- **Private repos and credentials.** Public repos over anonymous HTTPS
  only. The tool never stores or prints a credential.
- **Inferring dependencies** from build files or package metadata (ADR
  0004 rule 5). Only `.gitmodules` is followed.
- **Building or checking out** anything. Sources stay bare.
- **`migrate --to` copying `sources/`.** Documented as a limit (criterion
  10); copying is separate work.
- **`status` and `show` reporting sources.** Coverage marks are spec
  0032 (number later taken by spec 0032; pairings is now unnumbered, see TODO.md).
- **`--json` for existing commands.** `verify` gains source checks in
  its current human output only; its envelope is the queued `--json`
  retrofit (TODO.md).
- **`llm-preserver schema <name>`** (ADR 0005 rule 7). Nothing here
  takes a structured input file; pairings will add it.

## Notes

- **Older tools and the marker bump (resolved 2026-12-10).** ADR
  0004's consequences said an older tool could still read the archive
  after the bump. Today's `archive.require_archive` refuses every
  command on a newer marker, so that was not true. Criterion 6a splits
  the gate going forward, ADR 0004's consequence line is corrected,
  and `v0.1.0` (tagged 2026-12-10 at `44b34f7`) is the last marker-2
  tool.
- **Two checkpointed passes**, each with its own green gate: (1)
  envelope, `Reference`, marker bump with the read/write gate split,
  `sources add` / `sync` / `list`;
  (2) `pin` with submodule closure, `verify` coverage, docs sweep.
- **`--plan` and the network.** A `sync` plan may run `git ls-remote`
  (read-only, no objects) to say which refs would move; an `add` plan
  needs no network.
- **Tests need no network.** Upstreams are local bare repos. The
  `<git-host>/<owner>/<repo>` layout needs a test seam for `file://`
  URLs; the plan picks it (an injected URL mapper, not a public flag).
- **Open:** the minimum `git` version, picked from the features used
  (negative refspecs, `GIT_CONFIG_GLOBAL`, `--end-of-options`) and
  cited from git's release notes, not guessed.
- **Known risks** (from the 2026-12-10 plan review): the isolated git
  config drops the user's `safe.directory`, so an SMB archive owned by
  another uid may hit "dubious ownership" and needs a live NAS run;
  ref names can carry U+2028/U+2029, which `clean_text` does not strip
  (known gap); a Click usage error prints text without an envelope even
  under `--json`. `/security` is not run unless the owner asks.

## External references

To be retrieved in-session during implement (managed rule:
External-reference provenance); nothing has been fetched yet. Retrieval
dates and licenses are pinned where the values are used.

- **git fetch, refspecs, and pruning** —
  https://git-scm.com/docs/git-fetch . Criteria 1-2.
- **git fsck** — https://git-scm.com/docs/git-fsck . Criterion 8.
- **gitmodules format and relative submodule URLs** —
  https://git-scm.com/docs/gitmodules and
  https://git-scm.com/docs/git-submodule . Criterion 3.
- **git environment variables** (`GIT_TERMINAL_PROMPT`, config
  isolation) — https://git-scm.com/docs/git . Criterion 9.
- **git release notes** for the minimum version (Notes, "Open").

## Approved implementation plan

**Approved:** 2026-12-10 (Brian approved this plan, including the
assumptions in its read-back, which are confirmed spec behavior. It
replaces the first plan of the same day, which was not approvable
because it carried decisions D1-D4; those are resolved in criteria 2-4,
6a, and 9c.)

# Plan: 0031 Engine Sources

Spec: `docs/specs/0031-engine-sources.md` (status `draft` when planned; path made repo-relative for public-repo hygiene)

## Spec read-back
The spec adds a `sources` command group (`add`, `sync`, `pin`, `list`). It keeps each engine's git repo as a bare repo under `<archive>/sources/<host>/<owner>/<repo>.git`. Fetches never prune. Pinned commits, and recursively the submodule commits they point to, are held by tool-owned tags that an upstream rewrite cannot remove. `verify` proves the repos and pins are intact. Every new command speaks the ADR 0005 contract: `--json` envelope, `--plan`, no prompts, and exit codes mapped to fault domains. The archive marker goes to 3 on the first write under `sources/`, and gains `min_reader_version` so read and write gates can differ from now on.

- Gap: names for the envelope's `fault_domain` values. Assumed: lowercase, hyphenated forms of the existing exit-code table's Domain column (`success`, `archive-usage`, `user-input`, `local-environment`, `hub-side`, `integrity`, `interrupted`, `terminated`). `success` on exit 0, not null. `schema` = `llm-preserver.sources.<sub>/1`.
- Gap: the `data` field names per command. Assumed (test-first pins them): add `{url, path, changed, plan}`; sync `{repos:[{url, path, moved:[{ref, old, new}], error}], plan}`; list `{sources:[{url, path, added_at, last_synced_at, size_bytes, pins:[...]}]}`; pin `{url, sha, pinned:[{url, sha, created}], unfetchable:[{path, url, sha, reason}], complete, plan}`. Envelope paths are absolute. `sources.json` stores `path` relative to the archive root, so a moved mount still works.
- Gap: repo identity. Assumed: the layout key `<host>/<owner>/<repo>` is the identity. `url` is stored as first supplied (trailing `/` trimmed). Re-adding the `.git` variant is the same entry. `--url` matching for `sync` and `pin` uses the key.
- Gap: what a re-`add` does. Assumed: if the entry exists and the bare repo directory exists, it is a no-op with no network (`changed: false`); `sync` does refreshes. An entry whose repo directory is gone gets re-fetched.
- Gap: `pin` on an undeclared URL. Assumed: exit 2, with `sources add` in `next`.
- Gap: `last_synced_at`. Assumed: a successful `add` sets it too.
- Gap: a `sync` where some repos fail. Assumed: it carries on past per-repo failures, lists them all, and exits with the first failing repo's code.
- Gap: `sources.json` with a newer `schema_version`. Assumed: every `sources` command, and verify's source pass, reports it as newer at exit 1 ("upgrade"). Never exit 5.
- Gap: the `Reference` "target `schema_version`" for the `commit` kind. Assumed: `sources.json`'s schema_version when the link was made. The target id is the source URL.
- Gap: how pins and closures are stored. Assumed: each pin stores only its direct submodule links as `commit` References, plus an `unresolved` list `{path, url, sha, reason}`. Each submodule repo has its own pin entry, so the full closure is derived, not stored twice.
- Gap: HTTPS submodule URLs with userinfo, a port, or a path deeper than owner/repo. Assumed: listed as unfetchable with a reason, and userinfo is redacted.
- Gap: the env passthrough list (crit 9) leaves out `PATH`. Assumed: git is resolved to an absolute path in the parent and the child gets no `PATH`. If the macOS `/usr/bin/git` shim or Homebrew git needs it, add `PATH` and amend the spec.
- Gap: the marker on a `migrate --to` destination. Assumed: initialized at layout version 2, not 3. The copy holds `models/` only, and crit 6a says migrate never stamps 3.
- Gap: `verify --staging`. Assumed: it skips source checks.
- Gap: `--plan` takes no claim, because creating the claim marker is a write.

## Files to touch

Scope is well over 5 files. The orchestrator must get the human's OK (AGENTS.md rule).

### Pass 1: envelope, Reference, marker split, add / sync / list

New:
- `src/llm_preserver/archive_marker.py`: moved here out of `archive.py` (277 lines, at the limit). Holds the marker read/write, `SCHEMA_VERSION = 3`, `LAYOUT_VERSION = 2`, and `min_reader_version` parsing (missing → equals `schema_version`). `require_archive` stays the strict write gate, so a new caller that forgets fails closed. New `require_readable_archive` is the read gate. New `raise_marker_for_sources(root)` writes `{3, min_reader_version: 2}` before the first write under `sources/`, and refuses a marker-1 archive at exit 1 with `migrate` in `next`. `set_schema_version` never lowers the marker.
- `src/llm_preserver/envelope.py`: `CommandResult`, `NextCommand` (argv plus a `shlex.join` + `clean_text` shell string), the exit→fault_domain table, the JSON-lines stderr event writer, and a userinfo redactor applied at render time.
- `src/llm_preserver/references.py`: the `Reference` Pydantic model with `ref_version`, `kind` (only `commit` for now), target, pin (40-hex, lowercased) and `target_schema_version`.
- `src/llm_preserver/sources/__init__.py`, `errors.py` (one exception per exit code 1/2/3/4).
- `sources/urls.py`: parse, validate and map URLs to the layout key; redaction; the `UrlPolicy` seam (default HTTPS-only). Tests inject a `file://` policy.
- `sources/git.py`: the safe runner. It takes argv, a timeout, and a built-from-scratch env (`GIT_CONFIG_NOSYSTEM=1`, `GIT_CONFIG_GLOBAL=/dev/null`, `GIT_TERMINAL_PROMPT=0`, `LC_ALL=C`, plus the proxy/CA allowlist). Command-line `-c` overrides beat repo config: `credential.helper=`, `core.hooksPath=/dev/null`, `protocol.allow=never`, and `protocol.https.allow=always` from the policy. It checks the minimum version and scrubs stderr. ruff `S603`/`S607` need justified noqa or an absolute git path.
- `sources/models.py`: the `sources.json` models (`schema_version`, entries with `url`, `path`, `added_at`, `last_synced_at`, `pins`). The pin shape is defined now so the file format does not change in pass 2.
- `sources/store.py`: load (detects a newer schema) and atomic save, under the `sources.json` claim (leaf `sources/`).
- `sources/refs.py`: before/after `for-each-ref` snapshots and diff; `ls-remote` parsing for the sync plan (skips `^{}` and non-heads/tags).
- `sources/add.py`: `git init --bare --template=`, set `gc.auto=0` and `fetch.prune=false`, fetch with the three refspecs, write the entry last.
- `sources/sync.py`, `sources/listing.py` (size by walking the repo without following symlinks; no git network calls).
- `src/llm_preserver/cli/sources_cmd/__init__.py` (Typer sub-app, `add_typer(name="sources")`), `add.py`, `sync.py`, `list_cmd.py`, `output.py` (one result object, two renderers).
- `tests/git_shapes.py`: builds upstream bare repos locally (commits, tags, gitlinks via `update-index --cacheinfo 160000`), with isolated git env.

Modified:
- `src/llm_preserver/archive.py`: marker code moves out. Re-export with explicit `__all__`, since mypy strict has no implicit re-export.
- `src/llm_preserver/cli/__init__.py`: register `sources_cmd`.
- `src/llm_preserver/cli/archive_cmds.py`: `status` and `show` use the read gate.
- `src/llm_preserver/views/build.py`: read gate.
- `src/llm_preserver/verify/core.py`: read gate. Skip the manifest rewrite when the marker's `schema_version` is newer than the tool, and flag that on the report.
- `src/llm_preserver/verify/models.py`: add the report flag.
- `src/llm_preserver/cli/verify_cmd/command.py`: read gate on the `--staging` path; print the "manifests not rewritten" note.
- `src/llm_preserver/migrate/execute.py` (278 lines, near the limit): raise the marker to `LAYOUT_VERSION` only, never lower it. This is a net ±2-line change; if it crosses 300, move `_flip_marker_when_converted` into `migrate/guards.py`.
- `src/llm_preserver/migrate/copy.py`: initialize the `--to` destination at `LAYOUT_VERSION`.
- `src/llm_preserver/pull_claim.py` (226 lines) and `pull_marker.py`: a keyword `activity="pull"` reaches every message. The ".staging directory" hint names `marker.parent` instead.
- Unchanged on purpose (they keep the strict gate): `pull.py` (299 lines, do not touch), `pull_prepare.py`, `pull_cmd.py`, `remove/plan.py`, `migrate_cmd`, `discover_cmd`, and `init`.

Existing tests that change (test-first edits them, does not duplicate them):
- `tests/test_archive_schema.py`: `test_archive_schema_version_is_two` becomes `_is_three`, plus `LAYOUT_VERSION == 2`. Init test: also assert `min_reader_version == 2`. The newer-refused and v1-readable tests are kept.
- `tests/test_migrate_marker.py`: the four `== SCHEMA_VERSION` asserts are retargeted to `LAYOUT_VERSION`.
- `tests/test_cli_migrate_to.py:87`: retargeted to `LAYOUT_VERSION`.
- `tests/test_cli.py:80`, `tests/test_cli_show.py:38`, `tests/test_archive.py:54` (marker 99) stay valid. No min_reader field means it equals 99, so they are still refused.
- `tests/test_pull_claim_*`: unchanged, because the default activity is `pull`.

### Pass 2: pin and submodule closure, verify coverage, docs, close-out

New:
- `src/llm_preserver/sources/pin.py`: validate (40-hex, any case → lowercase), `cat-file -e <sha>^{commit}`, create `refs/tags/llm-preserver/pinned/<sha>`, and walk the closure. Each repo's claim is held once in an ExitStack keyed by repo and never re-claimed (see risk on cycles).
- `src/llm_preserver/sources/submodules.py`: gitlinks via `ls-tree -r -z` (mode 160000). `.gitmodules` via `git config --blob=<sha>:.gitmodules` (includes are off for `--blob`; confirm in docs). Relative-URL resolution per the git-submodule docs. Unfetchable reasons.
- `src/llm_preserver/cli/sources_cmd/pin.py`.
- `src/llm_preserver/verify/sources.py`: `fsck --no-dangling --no-progress` (skipped by `--quick`). Each JSON pin must have its ref, and the ref must resolve to that commit. The stored `path` is checked against the layout key, with no symlinks and nothing outside `sources/`.

Modified:
- `src/llm_preserver/cli/verify_cmd/command.py` (169 lines): runs source checks when no `--repo`. An archive with sources but no models no longer returns early at "archive is empty". A source failure means exit 5.
- `src/llm_preserver/cli/verify_cmd/render.py`: source lines naming the repo and pin.
- `docs/cli.md`:
  - New `sources` section: idempotency, no-prune, pins and submodules, the envelope, a cron `sync` example.
  - Exit table (lines 709-718): git missing, too old, or unreachable is 3; a failed fetch or partial closure is 4.
  - Verify table (lines 1791-1797): source rows.
  - `migrate --to` copies `models/` only.
  - git listed as a prerequisite with its minimum version.
- `docs/data-structures.md`:
  - New: the `sources/` layout, `sources.json`, `Reference`.
  - Line 52: the marker example still says `1`.
  - Line 233: the archive-schema row says every command refuses; it becomes the read/write gate split.
  - Line 346: the Read-paths diagram still says `≤ 1`.
- `README.md` (lists `sources`, git prerequisite).
- Close-out: `pyproject.toml` and `uv.lock` → `0.2.0`; spec status; `docs/specs/README.md`; `TODO.md` Shipped entry and next-spec pointer (0032); `AGENTS.md` current-state; `docs/session-notes.md`.

## Order of operations

**Pass 1**
1. `/test-first` pass 1. Each rule once, at the lowest public level:
   - `test_archive_marker_gates.py`: min_reader default; the read gate allows `{4, min_reader 2}`; the write gate refuses it; `raise_marker_for_sources` 2→3 and never on plan; marker 1 refused at exit 1 with `migrate` in `next`; migrate never lowers a marker-3 archive.
   - `test_envelope.py`: shape, domain table, `next` argv/shell, no userinfo in either rendering.
   - `test_references.py`.
   - `test_source_urls.py`: the refusal table, `.git` and `/` stripping, host lowercasing, case collision with a declared URL, redaction.
   - `test_git_runner.py`: env built from scratch (a planted `GIT_DIR`, a hostile global config, `GIT_CONFIG_PARAMETERS` all ignored), a repo-local `credential.helper` not run, timeout, too-old version → exit 3, stderr scrubbed.
   - `test_sources_store.py`: newer schema is reported as newer; atomic write; the claim is held.
   - `test_sources_add.py`: layout, all branches and tags, repo config values, idempotent with no network, interrupted add retried, plan writes nothing.
   - `test_sources_sync.py`: `{ref, old, new}`; an upstream-deleted branch is kept; an upstream `llm-preserver/...` tag does not overwrite a local pin; `--url` filter; undeclared URL → exit 2; plan via `ls-remote` writes nothing.
   - `test_sources_list.py`: no git network calls (fetch and ls-remote spied to fail).
   - Claim wording with `activity="sync"`.
   - `test_verify_newer_marker.py`: full verify does not rewrite manifests and says so.

   Wiring tests:
   - `test_cli_sources.py`: one per command. Human output and `--json` agree; the same exit code with and without `--json`; stderr is JSON lines; archive path last plus `LLM_PRESERVER_ARCHIVE`; a held claim → exit 3 naming the activity.
   - `test_cli_marker_gates.py`: one parametrized test. Read commands (status, show, verify, views) pass the gate and write commands (pull, remove, migrate, discover, init) are refused on `{4, min_reader 2}`.

   Also make the existing-test edits listed above. Show the red output.
2. Move the marker code into `archive_marker.py`. Pure refactor; the existing suite stays green.
3. Build `sources add` end to end for one repo: urls, git, store, add, envelope, CLI, marker bump. This is the first runnable piece the user meets.
4. Read/write gate split across the callers; migrate never lowers; the `--to` marker; verify skips the manifest rewrite on a newer marker.
5. `pull_claim` activity wording; `sources sync` (with `--plan` via `ls-remote`); `sources list`.
6. `/review-check` green, then the **checkpoint**.

**Pass 2**

7. `/test-first` pass 2:
   - `test_sources_pin.py`: abbreviated SHA, branch or tag name, unfetched commit (`sync` in `next`), uppercase stored lowercase, idempotent re-pin, plan.
   - `test_sources_submodules.py`: relative URLs; recursion; every unfetchable reason (scp-style, ssh, http, file, `ext::`, gitlink missing from `.gitmodules`, userinfo); a partial closure exits 4 and keeps its pins; a re-pin fetches only what is missing; an A→B→A cycle keeps A's claim.
   - `test_verify_sources.py`: a corrupt object → exit 5 naming the repo; a missing pin → exit 5 naming the pin; `--quick` skips fsck but checks pins; `--repo` skips sources; a sources-only archive runs; a hostile `path` is refused.
   - Wiring: one CLI test for `pin` and one for verify with sources.
8. `pin` without submodules, then the closure walk, then verify coverage.
9. Retrieve the external references in-session: the minimum git version from the release notes for negative refspecs, `GIT_CONFIG_GLOBAL` and `--end-of-options`; the relative-URL rules; and whether fsck's exit status treats warnings as failures. Pin each with its retrieval date and license.
10. Docs sweep. Grep `schema_version`, `≤ 1`, `SCHEMA_VERSION = 2` and `0031` across `docs/`, `README.md` and `TODO.md`.
11. Close-out commit and `/review-check`, then the **checkpoint**.

## Risks / open questions
- **Repo-local config is an attack surface the spec does not name.** On a shared archive, a bare repo's own `config` can set `credential.helper`, `include.path` and similar keys, and isolating user and system config does not cover it. The plan counters this with command-line `-c` overrides. A test-first case should plant a hostile repo config.
- **Same-process re-claim deletes the live claim.** `pull_claim._refuse_unless_stale` treats a marker with this process's own pid as a leftover. A submodule cycle that re-claims a repo would delete its own claim. The closure walker must hold each repo's claim exactly once.
- **The claim marker lives inside the bare repo**, as `.llm-preserver-pull.json` in `<repo>.git/`. git ignores unknown top-level files. On release, `discard_empty_staging_leaf` will rmdir an empty repo dir and its owner dir, which is the wanted cleanup after a failed `add`, but the function's name no longer describes the job.
- **Telling "unreachable" (exit 3) from other fetch failures (exit 4) depends on parsing git/curl stderr.** `LC_ALL=C` keeps that parse stable. Expect edge cases.
- **A long first `add` is silent.** llama.cpp is hundreds of MB. The plan emits only per-repo start and end events, not streamed git progress. Confirm that is enough for agent liveness.
- **Some upstreams carry historical fsck findings**, such as zero-padded file modes. If fsck exits non-zero on those, verify would exit 5 forever. Check this live.
- **The live NAS run is owed:** `safe.directory` and "dubious ownership" under isolated config (noted in the spec), and git object writes and lockfiles on SMB.
- **The spec's ggml example may not hold.** From memory, not verified: current llama.cpp may vendor ggml in-tree rather than as a submodule. Do not count on llama.cpp for the live submodule check; pick a repo whose `.gitmodules` is confirmed.
- **Known gaps from the spec:** `clean_text` does not strip U+2028/U+2029 in ref names in human output (the JSON escapes them); a Click usage error under `--json` prints no envelope.
- **A fresh `init` now writes marker 3**, so `v0.1.0` cannot open new archives. The spec intends this; it should go in the release notes.
- **Version is unconfirmed:** the exact git minimum comes from step 9.

## Out of scope (won't touch)
- Forge APIs, `gh`, LFS, release assets, wiki special-casing.
- Scheduling; keeping unpinned force-pushed heads; `sources remove` and unpin.
- Private repos and credentials.
- Dependency inference beyond `.gitmodules`; checkouts and builds.
- `migrate --to` copying `sources/`; `status`/`show` reporting sources.
- `--json` for existing commands, including verify's envelope.
- `llm-preserver schema`.
- Fixing `clean_text`'s line-break gap.
- Any edit to `pull.py` (299 lines).
- `/security`, unless the owner asks.

### Amendments to the approved plan (Checkpoint 1, approved by Brian 2026-12-10)

The plan above stays as approved. These changes from the pass 1 review
override it where they conflict, and the success criteria carry them:

1. Pins live at `refs/llm-preserver/pinned/<sha>`, not
   `refs/tags/llm-preserver/pinned/<sha>` (pass 2 `pin.py`, criteria
   2-3, ADR 0004 rule 4). The negative refspec is dropped; the fetch
   refspecs cover only `refs/heads/*` and `refs/tags/*`.
2. Repo-config allowlist and `objects/info/alternates` refusal at exit
   5 before any git call on an existing bare repo (criterion 9).
3. `add` preflights `git` and a read-only `ls-remote` before any write;
   `list` and `verify` report undeclared repo directories (criteria 1,
   4, 8).
4. The `sources.json` claim retries for about 5 seconds; a sync keeps
   `moved` when only its timestamp write fails (criterion 9c).
5. A stall timeout (below 1 KB/s for 5 minutes) under a 24-hour cap
   replaces the fixed one-hour fetch timeout (criterion 9).
6. The git child gets `HOME` set to a nonexistent path (criterion 9).
7. The URL scheme is stored lowercased (criterion 9a).

## Phase handoff

### Pass 1 test-first (2026-12-10)

- **Scope audit:** clean. Every changed path is under `tests/`; nothing
  under `src/`, no shared-fixture edits (`tests/conftest.py`
  unchanged).
- **New test files:** `tests/git_shapes.py`, `tests/sources_shapes.py`
  (helpers); `test_archive_marker_gates.py`, `test_envelope.py`,
  `test_references.py`, `test_source_urls.py`, `test_git_runner.py`,
  `test_sources_store.py`, `test_sources_add.py`, `test_sources_sync.py`,
  `test_sources_list.py`, `test_pull_claim_activity.py`,
  `test_verify_newer_marker.py`, `test_cli_marker_gates.py`,
  `test_cli_sources.py`, `test_cli_sources_sync_list.py`.
- **Edited existing tests:** `test_archive_schema.py`,
  `test_migrate_marker.py`, `test_cli_migrate_to.py`, and
  `test_archive.py::test_init_writes_versioned_root_marker` (not named in
  the plan; it pinned the rejected marker value 2).
- **Red run (orchestrator re-run):** 140 failed, 2784 passed, 5 skipped.
  129 `ModuleNotFoundError` on the four planned modules
  (`llm_preserver.sources`, `.archive_marker`, `.envelope`,
  `.references`); 9 behavior-level `AssertionError`s (the current gate
  refuses a newer marker; `init` writes no `min_reader_version`; marker
  still 2); 2 `TypeError`s on the planned `claim_pull(activity=...)`
  keyword, accepted as the missing-parameter form of a missing symbol.
  The five existing write rows of `test_cli_marker_gates.py` pin
  current behavior and pass.
- **API the tests fix** (the plan named modules, not signatures):
  `CommandResult(schema, exit_code, message, data, next)` with derived
  `ok` / `fault_domain` and `to_json()`; `NextCommand(argv, why).shell`;
  `parse_source_url(url, policy)` -> `.url` / `.key`;
  `UrlPolicy(allow_file=False)`; `run_git(args, *, timeout, policy)`
  looks up `git` on `PATH` per call; `add_source(root, url, *, policy,
  plan)`; `sync_sources(root, *, policy, urls, plan)`;
  `list_sources(root)`; `load_sources` / `save_sources` with
  `{"schema_version": 1, "sources": [...]}` on disk; CLI seam
  `llm_preserver.cli.sources_cmd.URL_POLICY` read at call time.
  Test-chosen details beyond the spec: `..` path segments refused;
  `moved` carries full refnames; the "not rewritten" wording for
  verify.
- **Rejected-value search:** terms `"schema_version": 2`,
  `SCHEMA_VERSION = 2`, `understands up to`, `schema_version <= 1`,
  `_is_two`, `staging directory`, `check permissions on`. Kept matches:
  `src/llm_preserver/archive.py` (the implementation step changes it);
  marker-2 dicts in `test_archive_marker_gates.py` and
  `test_sources_add.py` (deliberate inputs: a marker-2 archive before
  the bump); `tests/test_records_v3.py:156` (record schema, unrelated);
  `docs/data-structures.md:233,346` (pass 2 docs sweep).
- **Next:** implement pass 1 (Order of operations steps 2-5), then
  `/review-check`, then Checkpoint 1.

### Pass 1 result (2026-12-10)

Implemented and committed as `2a98fed`, after two review-fix rounds
(Checkpoint 1 amendments above). Gate: 2988 passed, 5 skipped; ruff,
mypy (macOS and `--platform linux`), deptry clean. Live run against
`octocat/Hello-World` in a scratch archive: add, re-add no-op, sync,
sync --plan, list, `status` / `verify` on marker 3.

### Pass 2 test-first (2026-12-10)

- **Scope audit:** clean; only `tests/` changed.
- **New tests:** `test_sources_pin.py`, `test_sources_submodules.py`,
  `test_sources_submodule_links.py`, `test_verify_sources.py`,
  `test_cli_verify_sources.py`, `test_cli_sources_pin.py`; helpers
  added to `tests/git_shapes.py` and `tests/sources_shapes.py`; a `pin`
  row added to `test_cli_sources.py`'s held-claim test.
- **Red run (orchestrator re-run):** 62 failed, 2991 passed, 5 skipped.
  52 `ModuleNotFoundError` on `llm_preserver.sources.submodules`,
  `.sources.pin`, `.verify.sources`; 10 behavior-level failures
  (`sources pin` not a command yet; verify does not check sources yet).
- **API the tests fix:** `pin_source(root, url, sha, *, policy, plan)`
  -> `PinResult` (`url, sha, pinned[url, sha, created],
  unfetchable[path, url, sha, reason], complete, plan, exit_code`);
  `resolve_submodule_url(parent_url, url)`;
  `submodule_links(repo, sha, parent_url, *, policy)`;
  `verify_sources(root, *, quick)` -> `.problems[url, pin, detail]`,
  `.undeclared`. Relative-URL expectations were confirmed against git
  2.53.0's `git submodule init` and cited in the test.
- **Left open:** whether undeclared directories alone change verify's
  exit code (tests pin only that they are reported, never deleted).
- **Rejected-value search:** `refs/tags/llm-preserver`; one kept match,
  `tests/test_sources_sync.py:117`, asserts such an upstream tag
  arrives as an ordinary tag.

### Pass 2 review decisions (approved by Brian 2026-12-10)

These amend criteria 3, 4, 8 and 9b where they differ.

- **A. Exit code of a pin whose submodule repo is busy or altered.**
  The link is still listed as unfetchable, but the run exits with the
  most severe code among its failures: 5 (a repo failed the config
  check) over 3 (a repo's claim is held) over 4 (upstream failure).
- **B. `pin --plan` predicts, it never fails.** A plan that finds
  links it would not fetch (including a gitlink naming a tag object)
  lists them as unfetchable, reports `complete: false`, and exits 0.
  Refusals of the request itself (bad SHA, undeclared URL, unfetched
  commit) still exit 2.
- **C. Interrupted pins are visible.** `verify` lists, as information
  (no exit-code change), pin refs under `refs/llm-preserver/pinned/`
  that `sources.json` does not record, with `sources pin` as the fix,
  and prints one informational line for a recorded pin whose closure
  has unresolved links.
- **D. No fan-out cap.** A pin follows every submodule; docs say so and
  point at `--plan` to see the direct links first.
- **E. Case-only URL differences are a documented limit.** A submodule
  URL that differs from a declared source only in letter case is listed
  as unfetchable; the tool does not assume a host is case-insensitive.
