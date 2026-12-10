# 0006 — Produced Artifacts: Archiving Models You Made

**Status:** accepted
**Last updated:** 2026-12-10 (accepted by Brian; rule 10, versions of a
produced artifact, added at acceptance)

> **Scope note.** This ADR reverses one product decision and amends one
> rule of [ADR 0003](0003-one-directory-per-source-repo.md). The 0000
> non-goal "no cache or local-file import" (decided 2026-11-05) gains
> one exception: artifacts **produced** from archived inputs with a
> recorded recipe. ADR 0003's "one directory per source repo" gains a
> second id class for artifacts that have no source repo. Cache import
> stays out. Commands follow
> [ADR 0005](0005-agent-first-command-contract.md); recipes pin tools
> through [ADR 0004](0004-engine-source-preservation.md).

## Context

Every file in the archive today entered through `pull` and was checked
against a hash the hub published, or hashed on arrival when the hub
published none. That rule is why the archive can be trusted: each file
has a checkable origin. It also means the archive can only hold what a
hub publishes.

Two futures make that limit costly:

1. **The hubs go away, or stop serving what the owner needs.** Hugging
   Face or any other host can close, restrict access, or delete a repo.
   The archive then becomes the only source of the models it holds, and
   any new model the owner needs has to be made from what is already
   archived.
2. **The owner makes derivative works for their own use.** Quantizing a
   model for their hardware, abliterating or "derisking" it, merging
   models, or fine-tuning one on their own business process. These are
   the models the owner depends on most, and no hub holds them.

What the 2026-11-05 decision protected against was files of unknown
origin: a cache entry carries no record of which repo, revision, or
download produced it, so admitting it would put an unverifiable file
beside verified ones. A model the owner produced is different in kind.
Its origin is knowable, because the owner ran the process: the inputs,
the tool, the tool's commit, the command, and the settings all exist at
the moment of production. What is missing today is a way to record
them and check them.

Further forces:

- **Derivations chain.** A fine-tune is merged, the merge is
  abliterated, the result is quantized. A produced artifact can be the
  input to the next one, and the lineage only stays readable if every
  link is recorded.
- **Not every process reproduces.** GGUF quantization on CPU is likely
  deterministic; GPU calibration (EXL3), training, and abliteration
  generally are not bit-for-bit. A record cannot promise that re-running
  a recipe yields the same hashes.
- **Training data can be sensitive and large.** A fine-tune on a
  business process uses private data. Recording its hash is cheap;
  storing a copy may be unwanted or impractical.
- **Licenses carry forward.** A derivative of a model under a
  non-commercial or region-restricted license inherits those terms, and
  business use is exactly where that matters. Deciding compatibility is
  a legal judgment the tool cannot make.
- **Names must not collide with hubs.** A produced model named like a
  hub repo (`<owner>/<name>`) could later collide with a real repo, or
  with the owner's own upload of the same model.
- **The deterministic stance still binds** (0000). The tool cannot
  judge whether a derivation is good, and it does not run training or
  quantization.

## Decision

We will admit **produced artifacts** into `models/` under a reserved id
class, each with a recipe that names archived inputs, a pinned tool,
and the exact command, all checked before the artifact is stored. The
tool records, checks, and hashes; it never runs the production.

**1. Identity.** A produced artifact's id is `@<namespace>/<name>`,
stored at `models/@<namespace>/<name>/`. The owner chooses the
namespace (a personal or business name). Hub ids never begin with `@`
(the tool's own id rule, `ID_COMPONENT_RE`, requires a leading letter
or digit), so the two classes can never collide, and the path alone
says the artifact was made locally. Pairings (ADR 0004) reference
produced artifacts by the same id. Any character outside the hub id
alphabet would work as the marker; `@` reads as "mine" and is safe on
local filesystems and SMB.

**2. A recipe is required, and every input must already be archived.**
The recipe names:

- each **input model file** by archived path and SHA-256 (a hub model
  or another produced artifact);
- the **tool** that produced it, as a source repo and full 40-hex
  commit present in `sources/` (ADR 0004), with an optional patch;
- the **command**, verbatim, and any **config files** it read (a merge
  config, a training config, a quantization recipe), copied into the
  artifact's `recipe/` directory;
- each **auxiliary input** (imatrix, calibration set, training data) by
  SHA-256 and size.

Recording refuses unless every input model file matches its hash in
the archive and the tool commit exists in `sources/`. Commands and
copied configs pass the same secret scan as ADR 0004; a hit refuses.

**3. Auxiliary inputs are hashed always and stored by choice.** Each
auxiliary input is recorded by hash; storing a copy in the archive is
opt-in per input. An imatrix or calibration set is small and worth
keeping; a private training set may stay out, and the record says so.
Without the data the recipe cannot be re-run, but forcing confidential
or very large datasets into the archive would stop the owner from
recording the recipe at all.

**4. Outputs are hashed on arrival and locked.** The produced files are
hashed as they enter the archive, recorded with a new provenance value,
`produced`, and locked like any model payload (ADR 0001). From then on
`verify`, `status`, `show`, `views`, and pairings treat them like any
other artifact. The record carries ADR 0002's lineage fields:
`parent_models` lists every input model, and `artifact_type` is set by
the same evidence rules as a pulled artifact.

**5. Lineage chains.** Because inputs may themselves be produced, the
recipes form a graph from hub-verified roots to the artifact in use.
`show` walks it. A produced artifact whose inputs are all archived and
verified has an unbroken chain back to hub hashes.

**6. Licenses are carried, never judged.** The record lists the license
of every input model, copied from the inputs' records, and the
artifact's directory carries their license files. The owner may add a
license of their own for the derivative. The tool never decides whether
the terms allow the use.

**7. Reproduction is a recorded property, not a promise.** A recipe
states `deterministic`, `nondeterministic`, or `unknown`. A later,
optional check may re-run a `deterministic` recipe and compare hashes;
nothing in this ADR requires it.

**8. The tool never produces.** Training, merging, abliteration, and
quantization run outside the tool, on the owner's hardware, driven by
the owner or their agent. The tool's job starts when the outputs exist:
check the recipe, hash and admit the outputs, write the record.

**9. Cache and arbitrary local files stay out.** A file with no recipe
naming archived inputs is refused. Importing from Ollama, LM Studio, or
Hugging Face caches remains a non-goal.

**10. A produced artifact has versions, and versions never change.**
Re-quantizing, re-training, or re-merging under the same name makes a
new version, never an overwrite. Each admission gets the next integer
version and lands at `models/@<namespace>/<name>/v<N>/`, with the
format subdirectories of ADR 0001 beneath it. The version's identity is
its number plus the SHA-256 of its canonical recipe; a reference to a
produced artifact pins both (ADR 0004 rule 12, kind `produced`), so a
pairing or a downstream recipe always names the exact version it used.
Versions are removed only through `remove`, which refuses while any
pairing or recipe pins them. The recipe block and the record follow
ADR 0004 rule 12: each carries its own `schema_version`, and every
input is a pinned reference.

## Consequences

Easier:

- The owner's own quants, abliterated variants, merges, and fine-tunes
  enter the archive with the same fixity, locking, and verification as
  hub models.
- If the hubs disappear, the archive stays generative: new models can
  be made from archived ones, and each keeps a checkable chain back to
  the hub-verified original.
- Pairings (ADR 0004) can reference produced artifacts, so a fine-tune
  can be proven runnable offline like anything else.
- Business use gets a license trail: every derivative lists the terms
  it inherited.

Harder:

- **A second id class runs through the code.** Every place that parses
  or validates a model id (`layout.py`, the hub seam, `pull`, `remove`,
  `migrate`, `discover`) must recognize `@` ids and keep them away from
  hub calls. `pull` must refuse an `@` id with a clear message.
- **Record schema bump.** `produced` is a new provenance value and the
  recipe is a new block; older tool versions will report these records
  as newer, not corrupt (the precedent of issue #69).
- **Recipes without data are not re-runnable.** A fine-tune whose
  training set was not stored can be verified and run, but not
  rebuilt. The record says so; the owner chose it.
- **Versions accumulate.** Every re-production keeps the previous
  version's files until the owner removes it; a fine-tune iterated ten
  times holds ten copies unless older ones are removed.
- **Lineage can be long.** A chain of produced artifacts each needs its
  inputs archived; removing an input that a produced artifact names must
  be refused or warned about by `remove`.
- **The secret scan grows again**, now over training and merge configs,
  which can carry hub tokens and service keys.

Follow-on work (feature specs, in order):

1. **Produced artifacts** — the `@` id class, versions under `v<N>/`,
   the recipe schema, the admit command (validate, hash, stage, lock,
   record), `pull` refusal for `@` ids, `show` lineage, `remove`
   protection for pinned inputs and versions.
2. **Reproduction check** (optional) — re-run a `deterministic` recipe
   from archived inputs and compare hashes.

The same change that accepts this ADR revises the 0000 non-goal to name
the exception.

## Alternatives considered

- **Keep the 2026-11-05 non-goal unchanged.** The archive stays
  hub-only and purely verified, but the models the owner depends on
  most (their own) stay unprotected, and the archive stops being useful
  for new work once the hubs are gone.
- **General local-file import** (any file, origin asserted by the
  user). Reopens the problem the non-goal closed: files of unknown
  origin beside verified ones. A recipe that names archived inputs is
  what makes a produced file checkable.
- **A separate top-level tree (`produced/`).** Collision-free and
  explicit, but every command that walks `models/` would need a second
  root, and pairings, `views`, and `status` would treat two trees
  differently. A reserved id class in the same tree keeps one code path.
- **Use the owner's hub username as the namespace.** Natural if the
  owner later uploads, but it collides with the uploaded repo the
  moment it is pulled, and it ties local identity to an account on a
  host that may not exist later.
- **Run the production inside the tool** (`llm-preserver quantize`).
  Would make recipes exact by construction, but makes the tool a
  training and quantization frontend for every engine, against the 0000
  non-goal, and the owner's agent already runs these tools.
