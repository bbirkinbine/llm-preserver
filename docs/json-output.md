# `--json` fields: status, show, verify

The fields that `status`, `show` and `verify` write with `--json` (spec
0041). The envelope around them, shared with `sources`, `pair` and `admit`,
is described in
[`cli.md`](cli.md#--json---plan-and-agents). Adding a field keeps the schema
version; removing, renaming or changing the meaning of one raises it (ADR
0005).

Rules for every field:

- **Every key is always present.** `null` means the value is not known or was
  not asked for. An empty list means it was read and there is none.
- Ids are full, sizes are integer bytes, times are ISO-8601 UTC.
- Paths are absolute, except a file inside a model or version directory: that
  one is relative to it, as the record names it (`missing`, `unhashed`,
  `unrecorded`, a problem's `path`).
- The exit code is the same as without `--json`. On a stop `data` is `{}`,
  unless this page says otherwise.

```bash
# which archived models lack a shard, and which files are absent?
llm-preserver status --models --json | jq '.data.models[]
  | {model_id, sets: [.shard_sets[]? | select(.state == "partial") | {name, missing}]}
  | select(.sets != [])'
```

## Shared values

**`integrity`** is about bytes on disk. `status` and `show` always say
`not-checked`: they read records and never check a payload file. Only `verify`
gives a verdict.

**`shard_sets`** lists every sharded weight set the record names, complete
ones included, or null when no record could be read.

| Field | Meaning |
| --- | --- |
| `name` | The index's path, or `<dir>/<prefix>-*<ext>` for a set found by file name |
| `state` | `complete`, `partial`, or `unrecognized` (shard-shaped names that cannot be counted; the text output says `uncounted`) |
| `source` | Where `required` comes from: `safetensors-index`, `gguf-split-count`, `filename`; null when unrecognized |
| `required`, `archived` | Shards the set needs, and how many the record names |
| `missing` | The absent shards' file names |
| `names_disagree` | The file names contradict `required` |
| `note` | Why better metadata was not used, or what disagrees |
| `named_by` | The pairings that use the set: `{model_id, id, note}`, or null (below) |

A partial set is an advisory. It never changes `integrity` or the exit code.

`named_by` says who uses a set, which for a partial one can be why it is
partial. It lists the pairings naming at least one archived shard of the set
and none of the missing ones; one that names a missing shard is left out,
though it can still appear in `partly_paired_sets`. `model_id` is the id the
pairing is filed under, and `note` is its note as stored (a login in
front of a URL's host becomes `***`), or null. The newest
pairing with a note comes first, then the rest, newest first. An empty list
means that no such pairing exists. Null means that none was found but some
pairing could not be read. A list that is not empty can also lack a pairing
that could not be read. `notes` says so in `status` and `show`; in `verify` the
`pairings` section does, but under `--repo` only for pairings filed under that
model.

**`partly_paired_sets`** is on each pairing that `pair add`, `show` and
`verify` return. It lists the shard sets the pairing names some shards of but
not all, an empty list when there are none, or null when the pairing or any of
the records it needs could not be read. For a version you made, that means its
record or its recipe, so the field can be null beside a filled `shard_sets`. In
`show` it covers the shown model or
version only. `pair list` and `status` do not have it.

| Field | Meaning |
| --- | --- |
| `model_id` | The model the set is in; `@NAMESPACE/NAME/v<N>` for a version you made |
| `name` | The set's name, as in `shard_sets` |
| `required`, `named` | Shards the set needs (null when it cannot be counted), and how many the pairing names |
| `not_named` | The other shards: `{path, archived}`, with `path` relative to the model directory |

**`acquisition_scope`** has one entry per artifact, or is null when no record
could be read: `format`, `quantization`, `source_repo`, `scope`, `revision`.

| `scope` | Meaning |
| --- | --- |
| `whole-repo` | A `pull --whole-repo` archived every file the repo had at `revision` |
| `selective` | The artifact started as an `--include` pull |
| `unknown` | Archived before record schema 8, or not known to be whole |
| `not-applicable` | A version you made (`admit`) |

`revision` is the commit the scope was recorded at. It does not say the
archived bytes are still that commit's: a file can be replaced later, and
each file keeps its own commit and hash in the record.

**`record_problems`** lists what the record itself lacks: `no-record`,
`record-unreadable`, `newer-record-schema`, `no-license`,
`missing-checksums`. `status`, `show` and `verify` give the same record facts
for the same model or version. `status` does not read recipes, so a version
whose recipe needs a newer tool shows that only in `show` and `verify`.

**A pairing entry** is the object `pair list --json` gives, plus
`partly_paired_sets` in `show`.

**`notes`** holds the one-line warnings the human output would print.

## `status` (`llm-preserver.status/1`)

`data`: `archive`, `models`, `engine_sources`, `engine_sources_error`,
`notes`.

`models` is null under `--engines`. It lists hub models by id, then produced
versions:

| Field | Meaning |
| --- | --- |
| `model_id`, `version`, `path` | `OWNER/REPO` with `version` null, or `@NAMESPACE/NAME` with its `N` |
| `formats`, `roles`, `total_size_bytes` | From the record; null when it could not be read |
| `base_model`, `base_model_archived` | The declared base, and whether the archive holds it (null without a base) |
| `integrity`, `record_problems`, `shard_sets`, `acquisition_scope` | [Shared values](#shared-values) |
| `pairing` | `{state, latest, proven}` |

`pairing.state` is the newest pairing's `proven` or `recorded`, else
`unpaired`, `unknown` (a pairing could not be read) or `newer` (it needs a
newer tool). `latest` is `{model_id, id, state, closure_incomplete, tests}` or
null. `proven` is the newest proven pairing's `{model_id, id}` or null.

`engine_sources` is null under `--models`. It is also null when the sources
cannot be listed, with the reason in `engine_sources_error` and exit 0. Each
has `url`, `path`, `missing`, `size_bytes` (null when missing),
`last_synced_at`, `sync_failed_at`, `pin_count` and `pairing_count` (null when
pairings could not be read).

## `show` (`llm-preserver.show/1`)

`data.kind` says which of three documents this is. All have `archive` and
`notes`. When `pairings/` cannot be read, every `pairings`, `unread_pairings`
and `unpinned_commits` is null.

**`model`**: `model_id`, `path`, `integrity`, `record_problems`, `record`,
`shard_sets`, `acquisition_scope`, `derived_models` (ids of archived repos
that declare this one as their base) and `pairings`. `record` is the model
record as read; its own `record_schema_version` versions it
([data structures](data-structures.md#the-record-schema-model-recordjson)).

**`produced`**: `model_id`, `versions` and `unread_pairings`. Each version has
`version`, `path`, `state` (`readable`, `newer`, `unreadable`), `error`,
`integrity`, `record_problems`, `record`, `recipe_sha256`, `recipe`,
`lineage`, `shard_sets`, `acquisition_scope` and `pairings`. `record`,
`recipe_sha256`, `recipe` and `lineage` are null for a version that is not
`readable`.

`record` and `recipe` come out as stored, with one exception: a login in front
of a URL's host becomes `***`.

`lineage.verdict` is `unbroken`, `not-hub-verified`, `not-fully-checked` or
`broken`. Beside it: `steps`, `roots`, `unverified_roots`, the version's own
`problems` and `unchecked`, and `inputs`. Each input has `kind` (`hub` or
`produced`), `model_id`, `version`, `path`, `hub_verified`, `provenance`,
`problems`, `unchecked`, `notes`, `see_above` and its own `inputs`.
`provenance` is the record's word for a hub file (`verified`,
`hashed-locally`, `unverified`), so it says why `hub_verified` is false. It is
null when the record has none, for a produced input, and after a failed check.

**`source`**: `url`, `path`, `missing`, `size_bytes`, `size_error`,
`added_at`, `last_synced_at`, `last_sync_failure`, `pins` (each stored pin plus
its `pairings`) and `unpinned_commits` (`{sha, pairings}`). A pairing here is
`{model_id, id, role, state, closure_incomplete}`, with `role` `engine` or
`dependency`.

## `verify` (`llm-preserver.verify/1`)

`data`: `archive`, `mode` (`full`, `quick`, `staging`), `repo`, `finished`,
`manifests_not_rewritten`, `models`, `produced`, `engine_sources`, `pairings`,
`abandoned_downloads`, `notes`.

`finished` is false when the run was interrupted (exit 130, 129 or 143) or hit
a disk error (exit 1). What had been checked by then is still in `data`.

Each entry of `models` has `model_id`, `path`, `integrity` (`valid`,
`complete`, `incomplete`, `invalid`, `no-record`, `record-unreadable`),
`layout` (`ok`, `unmigrated`), `offending_repo`, `problems` (`{path, detail}`),
`unhashed`, `unrecorded`, `manifest_regenerated`, `manifest_error`, and the
shared `record_problems`, `shard_sets` and `acquisition_scope`.

`produced`, `engine_sources` and `pairings` are null when that section did not
run: there is nothing of the kind, or `--repo` leaves it out. Otherwise each
has `error`, which says why the section could not be checked (its other keys
are then null), and:

| Section | Fields | Each entry |
| --- | --- | --- |
| `produced` | `versions`, `strays`, `os_metadata` | `model_id`, `version`, `path`, `integrity`, `problems`, `unchecked`, `notes`, `record_problems`, `shard_sets`, `acquisition_scope` |
| `engine_sources` | `sources`, `undeclared` | `url`, `path`, `integrity`, `pin_count`, `problems` (`{pin, detail}`), `unchecked`, `unrecorded_pins`, `partial_pins` (`{sha, unresolved_count}`) |
| `pairings` | `pairings` | `model_id`, `id`, `path`, `integrity`, `problems`, `unchecked`, `closure_incomplete`, `notes`, `partly_paired_sets` |

`integrity` in these three is one of:

| `integrity` | Meaning |
| --- | --- |
| `intact` | Every check passed |
| `complete` | `--quick` found nothing wrong, but did not hash the version or run `git fsck` on the source |
| `not-fully-checked` | A check could not run; see `unchecked` |
| `problems` | See `problems` |
| `newer` | Needs a newer tool; nothing was checked |

A version's or pairing's `problems` are `{path, detail}`. `path` is the
version's own file, relative to the version; or the file a recipe or pairing
pins, as `OWNER/REPO/PATH` or `@NAMESPACE/NAME/v<N>/PATH`; or null when no file
is involved. Pairings hash no payload, so `--quick` leaves them `intact`.

Under `--quick`, `notes` says which checks were skipped.

`abandoned_downloads` lists `model_id`, `path`, `total_bytes` and
`file_count`, or is null when `.staging/` cannot be read. Under `--staging` it
is the only section filled in.

An unknown `--repo` (exit 2) carries `known_ids` in `data`.

`next` holds the command each finding calls for: `sources pin` for a pin ref
that `sources.json` lacks, `migrate --plan` for an unmigrated layout, and
`verify --staging` for abandoned downloads. `show` offers `sources add` for a
URL that is not declared; that one fetches the repo.

**stderr** carries JSON lines only:

| `event` | Fields | When |
| --- | --- | --- |
| `model-start` | `model_id`, `file_count`, `recorded_bytes` | A model's files are about to be checked (a produced version reads `@NAMESPACE/NAME v<N>`) |
| `file-start` | `path`, `size_bytes` | A file is about to be hashed |
| `manifest-not-refreshed` | `model_id`, `error` | The sidecar could not be written; also in `manifest_error` |
| `note` | `message` | `--model` was used instead of `--repo` |
