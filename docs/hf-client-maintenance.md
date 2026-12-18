# Hugging Face client maintenance

`llm-preserver` supports `huggingface_hub>=1.26.0,<2`. The lower bound is a
security floor: 1.26.0 contains the `local_dir` path-containment fix for
CVE-2026-15717. The upper bound treats a future major version as potentially
breaking until this repository deliberately qualifies it.

The exact version in `uv.lock` is the reproducible development and ordinary-CI
version. It may advance within 1.x without raising the declared minimum. Raise
the minimum only for a security fix, a newly used API, or an explicit decision
to end support for older clients.

`hf-xet` is a direct dependency bounded to one minor line, `>=1.8.2,<1.9`
(spec 0030, issue #85), under the same platform marker `huggingface-hub` uses
for it. Before #85 it arrived only through `huggingface-hub`'s own `>=1.6.0,<2`
requirement, and a fresh `uv tool install` ran 1.8.0, then 1.8.2, while the
lock said 1.6.0. Moving to a new hf-xet minor line is a deliberate change:
widen the bound, relock, and run the contracts below. The README install
exports the lock as constraints, so the tool runs the locked versions; every
pull logs them, and each newly fetched file records them.

## Qualify a proposed update

Use a dedicated dependency-update branch. Before changing the lock, read every
official release entry from the currently locked version through the proposed
version at <https://github.com/huggingface/huggingface_hub/releases>. Pay
particular attention to `HfApi`, `ModelInfo`, downloads and `local_dir`, HTTP
transport, exceptions, authentication and tokens, gated repositories, logging,
and Python-version requirements.

Refresh only the relevant packages, then record the exact resolution:

```bash
uv lock --upgrade-package huggingface-hub --upgrade-package anyio
uv sync --locked
uv run python -c 'import huggingface_hub; print(huggingface_hub.__version__)'
```

Run the deterministic gate and advisory scan:

```bash
uv run ruff check .
uv run ruff format --check .
uv run mypy src/
uv run pytest
uv run --with pip-audit pip-audit
```

Then qualify both supported endpoints without rewriting `uv.lock`:

```bash
uv run --frozen --with 'huggingface-hub==1.26.0' pytest \
  tests/test_hf_client_compatibility.py tests/test_hf_client_progress_contract.py \
  tests/test_hf_client_cache_probe.py tests/test_hub_progress_bridge.py \
  tests/test_hub.py tests/test_hub_discovery_client.py tests/test_hf_logging.py \
  tests/test_hf_client_rate_contract.py tests/test_hf_client_rate_xet_contract.py \
  tests/test_hub_http_path.py tests/test_hub_throttled_bar.py tests/test_hf_rate_timing.py \
  tests/test_hf_rate_burst.py
uv run --frozen --with 'huggingface-hub<2' pytest \
  tests/test_hf_client_compatibility.py tests/test_hf_client_progress_contract.py \
  tests/test_hf_client_cache_probe.py tests/test_hub_progress_bridge.py \
  tests/test_hub.py tests/test_hub_discovery_client.py tests/test_hf_logging.py \
  tests/test_hf_client_rate_contract.py tests/test_hf_client_rate_xet_contract.py \
  tests/test_hub_http_path.py tests/test_hub_throttled_bar.py tests/test_hf_rate_timing.py \
  tests/test_hf_rate_burst.py
uv run --frozen --with 'huggingface-hub==1.26.0' --with pip-audit pip-audit
uv run --frozen --with 'huggingface-hub<2' --with pip-audit pip-audit
```

`pull --progress` (spec 0026) leans on two client behaviors that are not
documented API, so a release can change them without an error; the offline
contract tests above are what catch it, and the compatibility workflow runs
them at the floor and at latest 1.x:

- **`tqdm_class` and `update_transfer`.** `hf_hub_download` accepts a
  `tqdm_class`, and the client finds an `update_transfer(n)` method on it by
  `getattr` to report network bytes, on plain HTTP and Xet alike. A release
  that renames or drops that lookup degrades progress silently to per-file
  updates. Pinned by `tests/test_hf_client_progress_contract.py` (the real
  client, offline, through a mock transport) and
  `tests/test_hub_progress_bridge.py` (the bridge class, including the
  client's Xet reporter driven with fake reports; it imports the private
  `utils._xet_progress_reporting` module, so a move there fails this test
  first).
- **`try_to_load_from_cache`.** The pull probes the local Hugging Face cache
  with this function before each download, to report a file the client
  copies from its cache rather than the network. Pinned by
  `tests/test_hf_client_cache_probe.py`.

`pull --max-rate` (spec 0028) leans on three more, pinned by
`tests/test_hf_client_rate_xet_contract.py` (the real client, offline, with a
fake endpoint that offers Xet) and `tests/test_hf_client_rate_contract.py`:

- **`constants.HF_HUB_DISABLE_XET` read at call time.** A capped download sets
  it for the length of the call to force plain HTTP. A release that copies the
  value at import, or adds a Xet call site that does not check it, sends capped
  pulls to Xet, where the cap does nothing.
- **`constants.DOWNLOAD_CHUNK_SIZE` read at call time** by `http_get`'s read
  loop. The cap sets it to about one second of the rate.
- **The plain-HTTP size refusal.** `http_get` raises a plain `ValueError`
  ("too large to be downloaded") for a file over
  `constants.MAX_HTTP_DOWNLOAD_SIZE`; the tool recognizes it by that text and
  turns it into a clean exit 2. A reworded message turns it back into a
  traceback.

The plain-HTTP retry after a SHA-256 mismatch (spec 0030) adds two more,
pinned by `tests/test_hf_client_http_retry_contract.py`:

- **Xet is chosen only when `xet_file_data is not None and
  is_xet_available()`** inside `_download_to_tmp_and_move`, and
  `is_xet_available()` is `HF_HUB_DISABLE_XET` plus a metadata lookup for an
  `hf_xet` distribution. Turning the constant on for the call forces plain
  HTTP; `requested_transport` mirrors the same two facts without importing
  `hf_xet`.
- **`force_download=True` bypasses local copies in local-dir mode.** Without
  it the client returns a staged file whose etag matches, or copies one from
  the global cache, so a "retry" could hand back the same corrupt bytes and
  never touch the network.

An uncapped Xet download (issue #104) adds one more, in
`src/llm_preserver/hub/untyped_errors.py`:

- **`hf_xet`'s error text.** A failed download task is a bare `RuntimeError`,
  so the tool recognizes it by its first words (`Task error: ` and the other
  prefixes there), and a failed write by two phrases inside it. A reworded
  message turns it back into a traceback. `tests/test_hf_client_rate_xet_contract.py`
  makes the installed `hf_xet` fail a write offline and checks the result. It
  cannot produce the other phrase (`Internal Writer Error`, a write that fails
  mid-transfer), so when the locked `hf-xet` version changes, re-read the two
  `error.rs` files named in the module at the new tag.

The throttling bar also subclasses the client's own `utils.tqdm`, relying on
`_create_progress_bar` giving such a subclass the default bar's disable logic.
`tests/test_hub_throttled_bar.py` renders it through the real client.

When a release note in the range touches progress bars, `tqdm`, Xet progress
reporting, the HTTP download loop, Xet selection, or the cache layout, read those code paths in the new version as
well as running the tests.

The scheduled workflow is also available through `workflow_dispatch`. It
prints the resolved version for its floor and latest-1.x jobs, runs the offline
adapter contracts, audits each resolved environment, and performs anonymous
live metadata, discovery, and pinned download checks against public
`openai-community/gpt2`. It disables implicit tokens and stores all Hugging
Face state under ephemeral runner storage.

## When deeper live checks are required

The public canary proves the public Hub path only. If an intervening release
mentions authentication, token discovery, gated or private repositories, or
HTTP transport behavior, add a deliberate authenticated verification before
merging. Use a maintainer-controlled test repository and a least-privilege,
short-lived credential; never add that token to the public scheduled workflow
or include it in logs.

Treat an install/import failure, metadata or discovery failure, and download
failure as separate diagnoses. Do not infer live compatibility from a parsed
configuration file or a successful dependency install. Record the tested
version, commands, release-note range, and any follow-up in the update PR.
