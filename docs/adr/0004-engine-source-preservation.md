# 0004 — Engine Source Preservation

**Status:** accepted
**Last updated:** 2026-12-11 (rule 12 amended for forward-compatible reading, spec 0034; 2026-12-10: accepted by Brian; rule 12, versioning and
pinned cross-links, added at acceptance; amended the same day before
any implementation: rule 3 defers LFS, wiki, and release assets, so
the tool drives plain `git` and no forge API)

> **Scope note.** This ADR adds two areas to the archive and one kind of
> record; it amends nothing in [ADR 0001](0001-model-storage.md) or
> [ADR 0003](0003-one-directory-per-source-repo.md). `models/` keeps its
> layout, records, manifests, and immutability. The commands it implies
> follow [ADR 0005](0005-agent-first-command-contract.md).

## Context

The tool already protects against a model disappearing upstream: the
weights, card, license, and hashes are archived and verified. It does
nothing about the other half of a working model, the **engine source**.
If the repo that can run a model is deleted, made private, or
force-pushed past the commit that worked, the archived weights can
become unusable.

That risk is concrete for engine-specific formats. An EXL3 quant runs
only on an ExLlama-based engine; a GGUF quant using a newer tensor type
needs a llama.cpp at or after a given commit. A read-only audit of two
working inference hosts (2026-12-10) showed what "the engine" is in
practice:

1. **Engines run from git checkouts, several versions at once.** One
   host kept nine checkouts of one engine; different models were served
   by different versions. The unit to preserve is (repo, commit), not
   repo.
2. **Engines depend on other repos.** One engine pinned a separate
   kernel library at two versions; llama.cpp vendors ggml as a
   submodule. Losing a dependency repo breaks the engine as surely as
   losing the engine.
3. **Most checkouts were dirty.** Engine checkouts carried 1 to 16
   modified or untracked files, so a commit SHA alone may not describe
   what ran.
4. **Models and engines are many-to-many.** The same weights ran on
   different engines, and one engine served many models.
5. **A route loads more than one model file.** Vision projectors,
   speculative-decoding draft models, adapters, and the encoders and
   VAEs of image pipelines are separate files, often from separate
   repos. A record naming one model would call a route complete while
   its projector was missing.
6. **The settings that make a route work were hard won.** Context and
   RoPE scaling, tensor-parallel splits, speculative-decoding settings,
   custom chat templates, and tool-call parsers were found through
   benchmark runs. An agent could rediscover them, but slowly.

The owner's position (2026-12-10) sets the boundary: preserve the
**models and the source repos**, plus the launch settings and custom
template files that made each route work. Whoever rebuilds, in
practice an AI agent, works out the prerequisites from the source
(drivers, CUDA, system packages, Python packages, build steps) and
installs them. Service configuration beyond the launch line, container
images, binaries, toolchains, and host state are out of scope.

Two gaps remain even with models and source archived:

- **A bare git copy misses some of a repo.** Git LFS objects, GitHub
  Release assets (some engines ship their only prebuilt CUDA wheels and
  kernels there), and the wiki (a separate `.wiki.git` repo) are not in
  a clone. If the repo disappears, they go with it. (Rule 3, as
  amended, accepts this gap for now.)
- **Archived is not the same as runnable offline.** Engines and model
  code fetch files at load time: tokenizer files from the hub, tiktoken
  encodings, `trust_remote_code` modules (which can name another hub
  repo), nodes that download weights on first use. A route can be
  fully archived and still fail with the network gone. Only a test
  with the network off catches that.

Forces against:

- **Source does not guarantee a build.** A future toolchain may not
  compile a five-year-old engine, and prerequisites fetched from
  package indexes (PyPI, apt, the CUDA toolkit) can disappear too. This
  ADR accepts that risk by choice; it protects the parts that cannot be
  re-derived, not the parts an agent can reinstall or substitute.
- **New outside dependencies.** The tool must drive `git`. Fetching
  LFS objects or release assets would add `git lfs` and a forge API on
  top; rule 3 defers both.
- **A launch line is a secret surface.** Command lines and template
  directories can carry API keys or tokens.
- **The deterministic stance still binds** (0000, "no LLM and no tool
  judgment"). The tool cannot decide which engine runs a model, which
  commit is good, or whether an answer is good.

## Decision

We will archive engine source repos beside the models, record which
engine commit ran which archived model files with which launch
settings, keep every recorded commit reachable forever, and count a
pairing as proven only after an offline load test passes. The tool
records and checks; the human or the owner's agent declares.

**1. Layout.**

```text
<archive>/
  models/                                  # unchanged
  sources/sources.json                     # declared repos and options
  sources/<git-host>/<owner>/<repo>.git    # bare repo, full history
  pairings/<owner>/<repo>/<YYYY-MM-DD>-<engine>[-N]/
      pairing.json                         # source of truth
      PAIRING.md                           # generated
      patch.diff                           # optional, dirty checkout
      files/                               # optional: templates, parser
                                           #   configs the launch line names
      tests/<timestamp>.json               # offline load test results
```

`<git-host>` is the forge (`github.com`), not a machine name.
`pairings/` is keyed by the route's primary model source repo, mirroring
`models/` (ADR 0003), so a model's pairings are found by the same id.
Pairings live in their own tree rather than inside the model record:
that avoids a record schema bump and a manifest rewrite each time an
engine is paired, and the relation is many-to-many. The cost is that
`status` and `show` read two places.

**2. Sources are kept current and never lose a recorded commit.**
`sources/` is mutable on purpose: a sync fetches every declared repo so
newer engine versions are available offline. Fetches never prune, and
the fetch refspec never touches the tool's own ref namespace. Integrity
is git's object hashing, checked with `git fsck`.

**3. The tool archives what `git` fetches, and nothing a forge adds.**
*(Amended 2026-12-10, before implementation.)* The original rule let a
source opt in to its LFS objects, its wiki, and its release assets.
Those are deferred: the tool keeps git history and pins, and does not
re-implement forge features (a releases API client, rate limits, asset
manifests). The goal is that the archive holds what is needed to
rebuild if the upstream disappears, and under this ADR's own boundary
an agent rebuilds from source, which `git` alone preserves.

- A wiki is a separate git repo. Anyone who wants it declares
  `<repo>.wiki.git` as an ordinary source; it needs no special option.
- LFS objects and release assets stay outside the archive. Engine repos
  rarely use LFS. Release assets matter only for an engine whose
  prebuilt wheels or kernels cannot be rebuilt from its source; if one
  the owner depends on turns out to be such an engine, a later spec
  adds assets (hashed and locked like model payload, through an
  existing CLI rather than a hand-built API client) with its own
  amendment here.

**4. Pinning.** A pairing names full 40-hex commit SHAs only. Recording
a pairing creates a local ref for that commit under
`refs/llm-preserver/pinned/...` (outside `refs/tags/` and
`refs/heads/`, so no fetch refspec can reach it; amended 2026-12-10
before any pin was written, after review found that a tag namespace
can be overwritten on a case-insensitive filesystem), so it survives upstream
force-pushes and branch deletions. Submodule commits the pinned commit
points to are pinned the same way, in their own repos.

**5. Dependencies are declared, closure is mechanical.** The agent or
human declares each repo an engine needs, including repos with no
model attached (GPU enablement, evaluation harnesses). The tool follows
only what a file states: `.gitmodules` at the pinned commit adds those
repos automatically. It does not infer dependencies from build scripts
or package metadata.

**6. A pairing lists every model file the route loads.** Each entry
names an archived file by path and SHA-256 and a role (`primary`,
`projector`, `draft`, `adapter`, `encoder`, `vae`, `other`). Companion
files can come from any archived repo.

**7. A pairing carries what made the route work.**

- an optional patch (`git diff --binary` against the pinned commit);
  a pairing that declares a dirty checkout without a patch is refused;
- an optional launch line, stored verbatim as the human or agent
  supplied it; the tool never parses or rewrites it;
- optional files the launch line names (custom chat templates, parser
  configs), copied into `files/`.

Patches, the launch line, and copied files pass a secret scan before
anything is stored. A hit refuses the pairing, naming the file and
line, never the value.

**8. A pairing is checked before it is stored, and never changed
after.** Recording one refuses unless every listed model file is
archived and matches its hash, the commit exists in `sources/`, and any
patch applies to that commit. Refusals list every missing piece at
once. A changed route is a new dated pairing; the old one stays, so
the history of what worked is kept.

**9. Proven means it ran offline.** A pairing has two states:
`recorded` and `proven`. It becomes `proven` only when an offline load
test passes: with the network denied, the engine at the pinned commit
(patch applied) loads the listed files from the archive and answers a
declared prompt with output that meets a declared match rule. The
result is written to `tests/`, dated, with the engine commit and the
outcome; failures are kept too. A later failure does not erase an
earlier pass, but `status` shows the latest result. The tool executes
the test itself (the declared test command, once, with networking
denied) rather than accepting a result an agent reports: a
self-reported pass is a claim, an executed one is evidence. How
networking is denied and the match-rule vocabulary are spec
decisions.

**10. The archive reports what is not covered.** `status` marks every
archived model that no pairing references and every pairing that is
not `proven`. `verify` checks that every pinned commit still resolves,
every repo passes `git fsck`, and every patch and copied file matches
its hash. Together they answer "which of my models
could I not run if the internet went away."

**11. The tool never chooses.** It does not pick an engine for a
model, judge a commit or an answer good beyond the declared match
rule, upgrade a checkout, or install prerequisites. The only thing it
runs is the one-shot offline test of rule 9. The 0000 non-goal "not a
model server" stands.

**12. Every structure is versioned, and every link is pinned.** This
extends ADR 0001's `schema_version` convention to everything this ADR
and [ADR 0006](0006-produced-artifacts.md) add, so records can
reference each other and still be read after either side's format
changes.

- **Every on-disk structure carries an integer `schema_version`**:
  `sources.json`, each `pairing.json`, each test result, and the
  recipe block of a produced artifact. A tool
  loads older versions and reports a newer one as newer, never as
  corrupt (the issue #69 precedent). Migrations are hand-written per
  bump, as ADR 0001 already requires.
  *(Amended 2026-12-11, spec 0034.)* `sources.json` and `pairing.json`
  also carry the archive marker's `min_reader_version`: a tool reads a
  newer file within that version, ignoring the fields it does not know,
  and never rewrites a newer `sources.json`. "Reported as newer" now
  applies only beyond `min_reader_version`. A format change keeps
  `min_reader_version` when an older reader can safely ignore the new
  fields, and raises it when ignoring them would make a reader act
  wrongly (new references, or a changed meaning). The rule is in
  [`data-structures.md`](../data-structures.md) → Versioning.
- **The archive marker's `schema_version` bumps** (2 to 3) in the
  first spec that writes `sources/` or `pairings/`, not before. An
  older tool then refuses to write into the archive, because it does
  not know that a model it might `remove` is referenced by a pairing.
- **Every cross-link is a typed, pinned reference** carrying its own
  `ref_version`, a `kind`, the target's id, an immutable pin, and the
  target's `schema_version` when the link was made:

  | `kind` | id | pin |
  | --- | --- | --- |
  | `model-file` | model id + path | file SHA-256 |
  | `commit` | source repo | full 40-hex SHA |
  | `pairing` | pairing id (its dated directory) | `pairing.json` SHA-256 |
  | `produced` | `@namespace/name` + version | recipe SHA-256 |

  A `release-asset` kind (source repo + tag + name, pinned by file
  SHA-256) is reserved for the deferred work of rule 3; it is not
  defined until that work lands.

  A reference never names a mutable target alone: no branch names, no
  "latest", no unpinned model id.
- **Reverse links are derived, never stored.** "What references this
  file" is computed at read time by scanning pairings and recipes, the
  same principle ADR 0002 applies to derived lineage. Adding a link
  never rewrites its target, and `remove` uses the derived index to
  refuse deleting anything a pairing or recipe pins.

## Consequences

Easier:

- An upstream deletion or force-push no longer strands an archived
  model: every commit that ran it is held locally, with its local
  changes, and its launch settings.
- Newer engine versions are available offline, so an agent rebuilding
  later can try a newer commit and fall back to the pinned one.
- Load-time downloads surface while the internet still exists, as a
  failed offline test, instead of years later.
- The archive can say which models have no proven engine, which is the
  gap that matters most for engine-specific quants.

Harder:

- **Prerequisites are not preserved.** Python packages, system
  packages, drivers, and toolchains are reinstalled from their own
  sources at rebuild time. If one disappears, the agent must find a
  substitute or build it from source; the archive will not have it.
  Prebuilt release assets are in this group too until rule 3's
  deferred work lands.
- **A new outside dependency.** `git` becomes a documented
  prerequisite with a minimum version. No forge API and no `git lfs`.
- **The tool now runs a process.** The offline test executes a
  declared command on the host. It must be bounded (timeout, no
  network, no writes into the archive), and it needs the hardware the
  route needs, so it runs on an inference host, not on any machine
  that can see the archive.
- **A wider secret surface.** Launch lines and copied files come from
  production hosts. The secret scan is load-bearing and needs
  adversarial tests, not one regex.
- **Patches rot.** A saved diff applies to its pinned commit, not to a
  newer upstream.
- **Older tools lose access.** The archive marker bump (rule 12)
  stops a tool released before it from running *any* command on the
  archive, reads included, because the existing gate refuses every
  command on a newer marker. *(Corrected 2026-12-10: the accepted text
  said reading still works, which the gate did not allow.)* Spec 0031
  adds a `min_reader_version` to the marker so tools from then on can
  keep reading after later bumps, and the `v0.1.0` tag is the
  reinstallable tool for an archive still at marker 2.
- **Reverse lookups cost a scan.** Deriving "what references this" on
  each `remove` or `show` walks every pairing and recipe. That is cheap
  at archive scale (hundreds of records), and it is the price of never
  storing a link twice.

Follow-on work (feature specs, in order):

1. **Sources** — `sources add` / `sources sync`, no pruning, submodule
   repos, pinning, `verify` coverage, the
   archive marker bump to 3, and the reference model of rule 12.
2. **Pairings** — record schema with multiple model files and roles,
   `pair add` with the pre-store check, pinning, patches, launch line
   and copied files with the secret scan, the coverage marks in
   `status` and `show`.
3. **Offline load test** — `pair test`: the declared test run once with
   the network denied, the result recorded, `proven` derived from it.
   This is the queued smoke test (TODO.md), generalized to a pairing.

Locally produced models (the owner's own quants and variants) are not
covered here. Archiving them reverses the 0000 non-goal "no cache or
local-file import" and adds a new provenance class; that is
[ADR 0006](0006-produced-artifacts.md). Until it lands, a pairing
cannot reference such a model, because rule 8 requires every listed
file to be archived.

## Alternatives considered

- **Archive the whole run stack** (host baseline, service configs,
  container images, binaries, toolchains, a restore plan). Drafted
  earlier the same day and withdrawn: an agent can rebuild the host
  from the source, and the extra layers multiply size, secret exposure,
  and maintenance for things that can be re-derived. The launch line
  and custom templates were kept because they cannot be re-derived
  cheaply.
- **Git bundles per snapshot instead of bare repos.** Every update is a
  new large file, and incremental bundles chain fragile dependencies.
  Bare repos with pinned refs give the same guarantee and stay cheap to
  update.
- **Plain `git pull` into working clones.** Pull merges and can
  conflict, build output dirties the tree, and nothing stops a recorded
  commit from being garbage collected after an upstream force-push.
- **`git clone --mirror` with pruning.** A mirror's refspec covers all
  refs, so pruning deletes the tool's pinned refs, which upstream does
  not have.
- **Store pairings inside the model record.** One place to read, but
  every new pairing would rewrite the record and its manifest line, and
  the record schema would change for a many-to-many relation.
- **Accept a test result the agent reports** instead of running the
  test. Cheaper and keeps the tool from executing anything, but a
  reported pass is a claim the archive cannot check.
- **Let the tool infer which engine a model needs** (from format or
  host state). Rejected under the deterministic stance: the agent or
  human declares, the tool checks.
- **Fetch LFS objects, the wiki, and release assets from the first
  version** (the original rule 3). Deferred at the 2026-12-10
  amendment: it meant re-implementing forge features (a releases API
  client with pagination and anonymous rate limits, asset manifests, a
  wiki special case) for parts an agent rebuilding from source does not
  need. Plain `git` covers the preservation goal; the deferred parts
  can return one at a time if a real engine needs them.
