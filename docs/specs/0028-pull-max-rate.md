# 0028 — Pull Max Rate

**Status:** shipping (PR #80; live check on a real model owed)
**Last updated:** 2026-11-29

## Goal

A pull of a large model runs at whatever speed the link allows, and for
as long as it takes. On a shared home connection, a 150 GiB pull can
take the whole link for hours, and everything else on the network
slows down. The tool has no way to stop that today. The only fix is
traffic shaping outside the tool.

Add an opt-in download cap: `pull --max-rate <rate>`, with the same
value also read from `LLM_PRESERVER_MAX_RATE` so that agent-driven and
scripted pulls can be capped without editing their command lines.
With a cap set, a pull averages no more than the given rate. Without
one, a pull behaves exactly as it does today.

The mechanism follows from what the client allows (settled in-session
2026-11-29, see `## Notes`). The Xet client has no bandwidth setting.
The plain HTTP path reports each chunk from inside its read loop, so a
pause there slows the read itself. A capped pull therefore takes the
plain HTTP path, and the token bucket sits in the spec 0026 progress
bridge.

## Success criteria

1. `pull --max-rate <rate>` caps the pull's network download rate.
   Over any window of 10 s or longer, the average rate stays at or
   below the cap plus a small tolerance (one chunk of burst).
   A test drives the real client's `http_get` against a local server
   and measures the elapsed time.
   <!-- assumption: the tolerance is one client chunk (DOWNLOAD_CHUNK_SIZE)
   of burst plus timer jitter, not a percentage. -->
2. `<rate>` is a positive number with a `K`, `M`, or `G` suffix, read
   as KiB/s, MiB/s, or GiB/s. These are bytes, not bits, and the binary
   units match what `human_size` prints. `20M` = 20 MiB/s. A bare
   number with no suffix, zero, a negative value, or an unknown suffix
   is refused at exit 2 with a message that names the accepted forms.
   Lowercase `k`/`m`/`g` are accepted. Hints print the uppercase form.
   A rate below 64 KiB/s (`64K`) is refused at exit 2 with a message
   naming the minimum: below it the pauses between reads grow long
   enough for a server to drop the connection mid-file (review round,
   2026-11-29; the parser alone still accepts anything >= 1 B/s, the
   floor is enforced where the source is resolved).
   `docs/cli.md` gives the Mbit/s conversion, since ISPs quote link
   speed in bits.
   <!-- assumption: bytes with binary suffixes, bare numbers refused
   (forces an explicit unit). Alternatives: accept `Mbit`/`MB/s`
   spellings, or treat bare numbers as bytes/s. -->
3. `LLM_PRESERVER_MAX_RATE` supplies the cap when the flag is absent.
   The flag beats the env var. An empty value counts as unset. An
   invalid value is refused at exit 2 with a message that names the
   variable, so a typo in a cron environment is not silently ignored.
   <!-- assumption: an explicit `--max-rate` cannot turn off a cap set
   in the env; no `--max-rate 0` / `off` escape. -->
4. With a cap set, every file downloads over the plain HTTP path, Xet
   included. The pull says so once, at INFO, before the first transfer:
   that the cap is active, at what rate, where the value came from
   (`--max-rate` or `LLM_PRESERVER_MAX_RATE`), and that Xet is bypassed.
   The line prints only when there is something to download, so a no-op
   pull and `--plan` print none.
   A test proves which path was taken by spying on `xet_get` and
   `http_get` (the session 32 rule: a canary must prove its path).
5. Without a cap (flag absent, env unset or empty), output, the client
   call, and the download path are byte-identical to today. A
   differential test pins it, in the style of spec 0026's criterion 4.
6. The cap composes with `--progress`. Rates in progress lines reflect
   the capped speed, and the summary's average stays at or below the
   cap. A ranged-retry restart (`update_transfer` with a negative
   count, which the bridge already receives) does not earn burst
   credit.
7. With a cap set and no `--progress`, a TTY still shows progress.
   <!-- assumption: the throttling bar keeps the client's own tqdm
   rendering when `--progress` is off, instead of the bridge's
   render-nothing behavior. Otherwise `--max-rate` alone would make a
   TTY pull silent for hours. Off a TTY, output matches an uncapped
   pull apart from the criterion 4 INFO line. -->
8. The throttle can never fail a download or change the bytes, record,
   manifest, or exit code. An error inside the throttle drops to
   uncapped and logs once at WARNING, never a traceback (the same
   posture as the 0026 bridge). A Ctrl-C during a throttle sleep
   behaves exactly like a Ctrl-C during a transfer: exit 130 and the
   resume hint.
9. An interrupted capped pull prints a resume command that carries
   `--max-rate` with the value in effect, including a value that came
   from the env var. Same treatment as `--progress` / `--hf-logging`
   under spec 0007.
   <!-- assumption: an env-supplied cap is written into the hint as an
   explicit flag, so the pasted command is capped in any shell. -->
10. `discover` accepts `--max-rate` and passes it through to the pull
    flow it hands off to, like `--progress` (spec 0026 criterion 8).
11. *(The declared-size refusal below is superseded by spec 0029: a
    capped pull now defers those files and prints the uncapped
    follow-up. The undeclared-size transfer-time stop is unchanged.)*
    A planned file larger than the client's plain-HTTP limit
    (`constants.MAX_HTTP_DOWNLOAD_SIZE`, 50 GB at the lock) stops a
    capped pull at that file with a clean `PullUserError` (exit 2). The
    message names the file and says the cap cannot apply to it. Files
    earlier in the pull stay staged and resumable. Never a traceback
    (plan checkpoint D1, 2026-11-29).
    Amended in the review round (2026-11-29): the stop must not be a
    dead end hours into a capped transfer.
    - **A declared over-limit file refuses the capped pull before any
      transfer** (exit 2), in planning, after the advisories and before
      the size confirmation. The refusal names each such file and its
      size, then prints the uncapped recovery command for each, then
      the capped command for the rest as the final line. Nothing has
      been staged, so nothing is lost. `--plan` (capped) reports the
      same files and commands; it does not fail, since it transfers
      nothing anyway. Files in the plan that are already archived are
      not part of the check.
      Decided after the second review round (2026-11-29). The first
      amendment only warned at planning and stopped at transfer time.
      The adversarial reviewer reproduced the cost: pasting the uncapped
      command then deleted everything the capped pull had already
      staged (a pull clears its whole staging leaf, the queued
      `--include` staging bug), so the capped resume fetched it all
      again.
    - **The transfer-time stop stays for undeclared sizes.** A file the
      hub lists with no size, which the client then refuses, stops the
      pull at that file with the same two commands. Files staged before
      it can be lost to the same staging bug; `docs/cli.md` says so.
    - **The recovery command** pulls just that file uncapped: the same
      repo, archive, and pinned revision as the capped pull, with
      `--include <escaped path>` (`glob.escape`, the spec 0013 rule) and
      no `--max-rate`. It always starts with `env -u
      LLM_PRESERVER_MAX_RATE`, whichever source set the cap: the
      variable may be set in the shell the command is pasted into even
      when the flag set the cap (second review round: without the
      prefix, a flag cap over an exported variable printed an
      "uncapped" command that ran capped and stopped again). `env -u`
      on an unset variable does nothing.
12. While capped, the client's read size (`constants.DOWNLOAD_CHUNK_SIZE`)
    is set to about 100 ms of the cap, clamped to 8 KiB..1 MiB, and
    restored afterwards. Otherwise httpx reads a full 10 MiB at line
    rate between sleeps, so the network still sees full-speed bursts,
    and a long sleep at a low cap invites a server-side timeout (plan
    checkpoint D2, 2026-11-29).
    Amended in the review round (2026-11-29): the first version read one
    second of the cap, and the adversarial reviewer measured what the
    network sees (loopback server logging send times, real `http_get`
    and bucket): at a 1 MiB/s cap the sender ran at 11.7x the cap for
    about 200 ms and then sat idle for 800 ms, because each pause reopens
    the TCP window by one whole chunk. The read size is the burst size.
    A test now measures the server's send timing, not only the reader's
    average, and requires no 100 ms window above a small multiple of
    the cap once the initial buffers fill.
13. `docs/cli.md` documents the flag and the env var, the units, the
    Xet bypass and its cost (stated as measured: one HTTP stream per
    file, and no Xet chunk dedup, which saved about 1% on the one
    first-time pull measured on 2026-11-29; savings on re-pulls of
    related quants unmeasured), and OS-level traffic shaping (macOS
    `dnctl`/`pfctl`, Linux `tc`, router QoS) for anyone who needs a
    machine-wide cap. That covers other processes and Xet at full
    speed.

## Non-goals

- A monthly or total data budget. That is a different feature, and it
  was considered and declined in-session.
- Capping Xet transfers in place, or exposing Xet's concurrency
  settings (`HF_XET_FIXED_DOWNLOAD_CONCURRENCY` and similar). Those
  slow a transfer by an unknown amount and do not cap it. They are
  also undocumented vendor settings.
- A cap shared across concurrent pulls. Each process caps itself, so
  two capped pulls together can use up to twice the rate. Documented,
  not solved.
- Time-of-day schedules, adaptive or "polite" rates, or changing the
  rate mid-pull.
- Capping metadata calls (`model_info`, tree listings). Their bytes
  are small next to the payload.
- Capping uploads. The tool does not upload.

## Notes

- **Why the HTTP path** (checked in-session 2026-11-29 against the
  installed huggingface_hub 1.33.0 / hf_xet 1.6.0):
  - Every `HF_XET_*` name in the compiled `hf_xet.abi3.so` was
    listed. None caps bandwidth. The only download knobs are
    concurrency (`HF_XET_FIXED_DOWNLOAD_CONCURRENCY`,
    `HF_XET_CLIENT_AC_*_DOWNLOAD_CONCURRENCY`) and buffer sizes.
  - `http_get` calls `progress.update(len(chunk))` and then
    `update_transfer(len(chunk))` inside
    `for chunk in response.iter_bytes(...)` (`file_download.py`
    ~459-463). A sleep there stops the read, so the socket's receive
    window fills and the server slows to match.
  - Xet progress arrives through `progress_callback` from the Rust
    side. A sleep there does not pause the parallel fetch tasks.
- **Disabling Xet: where the switch lives.** `constants.HF_HUB_DISABLE_XET`
  is parsed from the environment when `huggingface_hub.constants` is
  imported. It is read as a module attribute at call time by
  `is_xet_available()` (`utils/_runtime.py`) and in
  `_download_to_tmp_and_move` (`file_download.py` ~2014-2025). So
  setting the env var after import does nothing. The plan must choose
  between (a) setting the env var before the first `huggingface_hub`
  import, which has the same timing hazard as spec 0008's `RUST_LOG`
  and needs an import-order tripwire test, and (b) overriding the
  constant for the pull's duration, which needs a contract test at the
  1.26.0 floor and the lock (spec 0022) so a release that moves the
  read fails CI.
  **Decided at /plan (2026-11-29): (b).** The CLI imports
  `huggingface_hub` before Typer has parsed `--max-rate`, so (a) could
  never serve the flag. `hub/http_path.py` saves and overrides the
  constant (and `DOWNLOAD_CHUNK_SIZE`, criterion 12) around each capped
  download and restores it in `finally`.
- **Bridge interaction.** `HubClient.download` passes `tqdm_class` only
  when `progress` is not None (`hub/client.py`). With a cap set, a
  `tqdm_class` must be passed even without `--progress`. Criteria 5 and
  7 together decide what that class renders.
- **Cost of the bypass.** Xet's chunk dedup can transfer fewer bytes
  than a file holds when the same chunks have already been fetched.
  The HTTP path always transfers the whole file. Under a cap, that
  shows up as a longer pull, not as more total traffic in the usual
  case (first-time pulls have nothing to dedup against).
  <!-- assumption: unmeasured; worth one live comparison on a re-pulled
  quant before the docs state it. -->
- Spec 0026 listed "throttling or bandwidth control" as a non-goal,
  which this spec now takes up.

## External references

- **huggingface_hub v1.33.0** (Apache-2.0): `file_download.py`
  (`http_get` read loop, the Xet/HTTP branch) and `utils/_runtime.py`
  (`is_xet_available`). Read from the installed package in-session
  2026-11-29. The implementation must cite the same files at a pinned
  tag URL, as `hub/progress_bridge.py` does, and recheck them at the
  1.26.0 support floor.
- **hf_xet 1.6.0** (Apache-2.0): no bandwidth setting. First seen as
  a string listing of the compiled module, then confirmed 2026-11-29
  against the xet-core source (https://github.com/huggingface/xet-core,
  Apache-2.0) at tag v1.6.0 (commit de71453) and at main (72635ea,
  hf_xet 1.8.0). The only download controls are concurrency
  (`HF_XET_FIXED_DOWNLOAD_CONCURRENCY`, an alias for the
  `HF_XET_CLIENT_AC_*_DOWNLOAD_CONCURRENCY` knobs) and reconstruction
  buffer sizes. The huggingface_hub environment-variable reference
  (https://huggingface.co/docs/huggingface_hub/package_reference/environment_variables)
  lists none either.
- **huggingface_hub source, both tags**: the `http_get` read loop, the
  size refusal, `is_xet_available()`, the Xet/HTTP branch, and the
  constants were checked 2026-11-29 at v1.33.0 and v1.26.0 from
  `raw.githubusercontent.com/huggingface/huggingface_hub/<tag>/src/huggingface_hub/`.
  The behavior is the same at both tags; only line numbers differ. One
  detail matters for criterion 11: the size refusal is the `elif` of
  `if resume_size > 0`, so a resumed transfer skips it.
- **OS shaping references for `docs/cli.md`** (retrieved 2026-11-29):
  dnctl(8) (https://keith.github.io/xcode-man-pages/dnctl.8.html);
  tc(8) ("Shaping occurs on egress", "Policing thus occurs on ingress",
  https://man7.org/linux/man-pages/man8/tc.8.html); tc-tbf(8)
  (https://man7.org/linux/man-pages/man8/tc-tbf.8.html); tc-mirred(8)
  for ingress through an ifb device
  (https://man7.org/linux/man-pages/man8/tc-mirred.8.html). The docs
  cite these pages and give no command recipe of their own.
- Rate units and the token bucket: **none (original)**.
