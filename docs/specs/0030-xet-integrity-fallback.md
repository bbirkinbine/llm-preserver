# 0030 — Pin the Xet client, record transports, retry over HTTP after a mismatch

**Status:** shipping (PR pending; live pull to a CIFS archive owed)
**Last updated:** 2026-12-10
**Issue:** #85

## Goal

A large preservation pull to a CIFS-mounted archive failed SHA-256
verification twice on the same 12.5 GB shard (issue #85). The expected
hash stayed constant; each attempt produced a *different* wrong hash;
the Xet client reported a successful reconstruction both times and
logged no warning. The tool's own hash gate caught both and kept the
corrupt bytes out of the archive. Rerunning with Xet bypassed (a
`--max-rate` pull, which forces plain HTTP) archived the same shard
cleanly.

Three gaps made that recovery manual and hard to reproduce:

1. **The Xet client is not pinned.** `hf-xet` reaches the project only
   through `huggingface-hub`'s own requirement (`>=1.6.0,<2` at 1.33.0),
   and the documented install, `uv tool install --editable .`, resolves
   fresh rather than from `uv.lock`. The lock says 1.6.0; the failing
   runtime had 1.8.0; a reinstall later picked 1.8.2. Two installs of one
   revision can run different Xet implementations.
2. **Nothing says which client fetched a file.** Neither the log nor the
   record names the `huggingface_hub` / `hf_xet` versions or whether a
   file came over Xet or plain HTTP, so a later fixity question ("which
   files came through the client that corrupted shards?") has no answer.
3. **A mismatch is a dead end.** The run stops at exit 5 and tells the
   human to retry, which repeats the same transport.

This spec closes all three: `hf-xet` becomes a direct, bounded
dependency installed from the lock; every pull logs the client versions
and every newly archived file records its client versions and
transport; and a mismatch on a file fetched through the client's
default (Xet-eligible) path is retried once over plain HTTP before the
pull stops.

The hash gate itself does not change. It is the reason the failure was
harmless, and the retry sits strictly behind it.

## Success criteria

### Pinning (decision: range plus a lock-honoring install, 2026-12-10)

1. `pyproject.toml` declares `hf-xet` directly with a bounded range,
   `>=1.8.2,<1.9`, under the same platform marker `huggingface-hub` uses
   for its own `hf-xet` requirement (so platforms without an `hf-xet`
   wheel still install). `huggingface-hub>=1.26.0,<2` is unchanged:
   spec 0022's range policy and its floor/latest checks stand.
2. `uv.lock` pins `hf-xet` 1.8.2. 1.8.2 is the newest patch release, not
   a confirmed fix for the CIFS failure; docs say so (criterion 17).
3. The documented install honors the lock: the README's
   `uv tool install` line passes constraints exported from `uv.lock`, so
   a tool install resolves the locked `huggingface-hub` and `hf-xet`.
   The command is verified in-session by installing into a scratch
   tool directory and reading the resolved versions back.
4. spec 0022's floor job still resolves (`huggingface-hub` 1.26.0 accepts
   `hf-xet>=1.5.1`, so the new lower bound is satisfiable there).

### Provenance (decision: record plus log, 2026-12-10)

5. Every pull that transfers at least one file logs one INFO line before
   the first transfer naming the resolved `huggingface_hub` and `hf_xet`
   versions (`hf_xet` reads as `not installed` when absent). Versions
   come from installed distribution metadata; the tool does not import
   `hf_xet` to read them (the `--hf-logging` lazy-import tripwire from
   spec 0008 keeps holding).
6. Each `downloading n of m` line names the transport the tool requested
   for that file.
7. Each `FileEntry` written for a newly transferred file carries the
   transport and the client versions it was fetched with. Record schema
   becomes **v6**; a v5 tool still loads a v6 record (extras are
   preserved) and flags it as newer, as with every earlier bump.
   Adopted, reused, and previously archived entries are not rewritten:
   their transport stays unknown (`null`), never back-filled.
8. The transport label states only what the tool knows (the "labels say
   what is known" rule). `http` when the tool forced plain HTTP (a
   capped pull, or `HF_HUB_DISABLE_XET` set), `http-fallback` for a file
   archived by the retry in criterion 9, and for the client's default
   path a label no stronger than the evidence: `xet` only if planning
   can establish from hub or client facts that the client takes the Xet
   path for this file, otherwise a neutral `client-default`. Which of the
   two is reachable is settled by the plan round against the client
   source at the lock and the floor (External references).
9. `MODEL-RECORD.md` and `show` surface the transport per file;
   `status` does not change.

### Fallback after a mismatch (decision: automatic HTTP retry, 2026-12-10)

10. When a file fetched through the client's default path fails the
    SHA-256 gate, the tool discards the staged bytes and the client's
    bookkeeping for that file (as today), logs one WARNING naming the
    file, the declared hash, and the hash it got, and re-fetches that one
    file over plain HTTP at the client's normal read size.
11. If the retried file matches, the pull continues and the file is
    archived with transport `http-fallback`. The exit status is what it
    would have been without the mismatch.
12. If the retried file also mismatches, the pull stops at exit 5 with a
    message naming both attempts' hashes and saying the file never
    entered the archive. Its bytes are discarded the same way.
13. No retry happens when this pull fetched the first bytes itself over
    plain HTTP (a capped pull, `HF_HUB_DISABLE_XET` set, or no `hf-xet`):
    a second try over the same transport is not a deterministic recovery.
    The existing exit-5 message is unchanged there. Bytes the pull
    *reused* (staging already held the file at its declared size, or the
    local Hugging Face cache held a copy) never crossed this pull's
    network, so they are re-fetched once over plain HTTP on any pull;
    a capped retry keeps the cap's pacing and read size (review round,
    decided 2026-12-10). Without this a corrupt cache copy was copied
    again on every re-run.
14. A file over the client's plain-HTTP size limit (50 GB at the lock)
    cannot be retried. Its mismatch stops at exit 5 with a message that
    says the HTTP fallback is unavailable for files over the limit.
    The limit is read through `hub/http_path.py`, as in specs 0028/0029.
15. The retry is one file, once. The pull never loops, never retries a
    hub-hashless file (there is no mismatch to detect), and never
    changes the transport for the remaining files.
16. With `--progress` the meter restarts the retried file rather than
    double-counting its bytes: progress and bytes-left count the file
    once, while the transferred total, the rate, and the estimate's
    average keep the discarded attempt's bytes, because the link carried
    them (checkpoint answer 3). The summary names what was discarded.

### Docs

17. `docs/cli.md` documents the retry, the exit-5 cases, the transport
    labels, and `HF_HUB_DISABLE_XET=1` as the whole-pull plain-HTTP
    switch (with its 50 GB limit). `docs/data-structures.md` documents
    the v6 fields. The README install section explains why the
    constraints flag is there. Nothing calls hf-xet 1.8.2 a fix.

## Non-goals

- **Making plain HTTP the default for network-mounted destinations.**
  Detecting a network filesystem is platform-specific and a policy
  choice with a throughput cost. Queued in TODO; `HF_HUB_DISABLE_XET=1`
  covers it by hand today.
- **A `--no-xet` flag.** The environment variable already exists and is
  honored; a second spelling adds surface without adding capability.
- **Exact `==` pins in `pyproject.toml`.** They would overturn spec
  0022's supported range and make its floor/latest checks meaningless.
  Exactness lives in `uv.lock` and the lock-honoring install.
- **Diagnosing the CIFS failure.** A controlled Xet-to-local-disk vs.
  Xet-to-CIFS run would separate an Xet regression from SMB
  backpressure. It needs the human's hardware and is recorded in TODO.
- **Back-filling transport for files already in the archive.** Unknown
  stays unknown.
- **Retrying anything but a hash mismatch.** Network and client errors
  keep their existing fault-domain mapping.

## Output contract

Mismatch, then a clean retry (stderr, WARNING then INFO):

```
WARNING sha256 mismatch for <path> from the client's default path: hub declared <hex>,
        local hash is <hex>; discarded — retrying once over plain HTTP
INFO    downloading <n> of <m>: <path> (plain HTTP, retry)
```

Both attempts mismatch (exit 5):

```
error [integrity]: sha256 mismatch for <path> on both attempts: hub declared <hex>,
the client's default path gave <hex>, plain HTTP gave <hex>; the file never entered
the archive
```

Exact wording is settled at the plan checkpoint; the facts each line
carries are the contract.

## External references

- `huggingface_hub` at v1.33.0 (lock) and v1.26.0 (support floor),
  Apache-2.0: how `hf_hub_download` chooses Xet vs plain HTTP
  (`_download_to_tmp_and_move`, `is_xet_available`, the
  `xet_file_data` metadata), and whether the choice is observable before
  or after the call. Decides criterion 8's `xet` vs `client-default`.
  Fetched in-session at plan time; provenance header goes beside the
  code that depends on it.
- PyPI metadata for `huggingface-hub` 1.33.0 and 1.26.0 (their `hf-xet`
  requirement and platform marker) and `hf-xet` 1.8.2, retrieved
  2026-12-10. Criterion 1 copies the marker.
- Upstream reports correlated in #85 (context only; nothing depends on
  them): huggingface/huggingface_hub#3643, huggingface/xet-core#604,
  huggingface/xet-core#1067.

## Implementation plan

Approved by Brian 2026-12-10 (plan round; ~23 files, over the 5-file
ask threshold, approved at the checkpoint).

**Criterion 8 resolved: `client-default`, never `xet`.** The client
chooses Xet inside `hf_hub_download` (`_download_to_tmp_and_move`:
`xet_file_data is not None and is_xet_available()`), from a HEAD the
tool never sees; `model_info(files_metadata=True)` siblings carry no Xet
marker; the client can also skip the transfer (staged file, HF-cache
copy). Nothing public reveals the path taken, so a file fetched through
the default path is labelled `client-default`. What the tool knows for
certain is when Xet is *off*: `HF_HUB_DISABLE_XET` set, a cap, or no
`hf-xet` distribution installed.

Checkpoint answers (all six recommendations accepted):

1. `hf-xet` not installed → transport `http`, no retry (same transport).
2. A file the client copies from the local HF cache records
   `transport`/`client_versions` as null (bytes from an earlier
   process); the cache probe runs on every pull to know this, relaxing
   spec 0026 criterion 4 (the probe is local and never raises).
3. Discarded bytes are excluded from progress and bytes-left, but
   counted in the rate and the estimate's average (the clock covered the
   failed attempt).
4. Pre-existing: with `HF_HUB_DISABLE_XET=1` a file over the HTTP limit
   escapes as a bare `ValueError` traceback. Mapped to an exit-2 message
   naming the variable.
5. `MODEL-RECORD.md` shows the client versions in the Transport cell.
6. Each mismatching file gets its own single retry.

Review round (2026-12-10). Both reviewers found the compatibility
workflow's new contract files outside the `pytest` command (missing `\`
continuations), with a pin test that only checked substrings; the test
now parses the step as the shell does. Fixed as well: a dropped link on
the retry's HEAD request escaped as a bare `ValueError` (the client
wraps it under `force_download=True`) and now maps like any dropped link
(exit 3); the exit-2 refusal names the cause the tool can establish
(`HF_HUB_DISABLE_XET` set, `hf-xet` not installed, or neither); the
mismatch messages say what supplied the first bytes (the client's
default path, a staged copy, or a cache copy) rather than always
blaming the default path; and the reused-bytes rule in criterion 13
(Brian's call).

The retry uses `force_download=True` inside an Xet-off context at the
client's default read size: without it, local-dir mode copies from the
global HF cache, and a corrupt cached copy would be "retried" without
touching the network.

Passes: 0 neutral splits (`records/schema.py` → `records/file_entry.py`,
`hub/client.py` → `hub/metadata_calls.py`, `pull_transfer.py` →
`pull_fetch.py`); 1 pinning; 2 hub seam (`requested_transport`,
`download_plain_http`, `installed_client_versions`); 3 schema v6 and
rendering; 4 transfer and retry; 5 docs and close-out.
