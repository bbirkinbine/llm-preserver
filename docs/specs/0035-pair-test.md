# 0035 — Pair test: the offline load test

**Status:** shipped (PR #95)
**Last updated:** 2026-12-11
**Depends on:** 0033, 0034

Approved by Brian 2026-12-11, with every inline assumption confirmed
as written, including a change of more than 5 files. Plan approved the
same day with the planner's three recommendations (read-only archive in
the sandbox, tmux and screen masked, CI unchanged) and its gap answers,
folded into the criteria below. After review round 1 the owner
approved five more recommendations the same day (criteria 2, 4, 5, 12
and 13 carry them): an empty or prompt-matching rule is refused, a
sandbox that fails to start is told apart with `--json-status-fd`, the
mask list grows and the docs list it exactly, `status` names an older
proven pairing, and the docs claim no more than a pass shows.

## Goal

Add `pair test`, ADR 0004 follow-on 3 (rule 9). A pairing today is
`recorded`: someone said this engine commit ran these archived files.
`pair test` turns that claim into evidence. It runs a declared test
script once, with the network denied. The script starts the engine,
loads the pairing's files from the archive, and answers a declared
prompt. The tool checks the script's output against a declared match
rule and writes the result, pass or fail, into the pairing's `tests/`
directory. A pairing with at least one passing result is `proven`.
`status`, `show` and `pair list` show the state and the latest result.
Together with spec 0033's coverage marks, this answers the question
the archive exists for: which models could I not run if the internet
went away. The command follows ADR 0005 (`--json` envelope, `--plan`,
no prompts) and ADR 0004 rule 12 (the result file is versioned). It
supersedes TODO.md's smoke-test item.

## Success criteria

1. **The command.**
   `llm-preserver pair test OWNER/REPO/PAIRING_ID --script FILE
   --prompt TEXT (--expect-contains TEXT | --expect-regex PATTERN)
   [--timeout SECONDS] [--plan] [--json] [ARCHIVE]`. `ARCHIVE` falls
   back to `LLM_PRESERVER_ARCHIVE`, as for `pair add`. The pairing is
   named by its qualified id, the form `status` prints for a pairing
   filed under another model. Exactly one `--expect-*` flag is
   required. `--timeout` defaults to 3600 seconds and must be a
   positive integer. <!-- assumption: one match rule per test, two
   kinds; a later spec can add more without a schema break because the
   rule is stored as {kind, value} -->

2. **The match rules.** `--expect-contains TEXT` passes when the
   script's stdout contains `TEXT` (case-sensitive substring).
   `--expect-regex PATTERN` passes when Python's `re.search` finds
   `PATTERN` in stdout. A pattern that does not compile is an input
   problem (exit 2). So is an empty value, which would match any
   output, and a rule that already matches the prompt text itself
   (`TEXT` in the prompt, or `re.search(PATTERN, prompt)` finds a
   match): an engine that echoes the prompt would pass without
   answering. The tool judges nothing beyond this rule (ADR 0004
   rule 11).

3. **What runs.** The tool reads `--script FILE` once. It writes that
   text to a private temporary directory and runs the copy with `bash`,
   so what ran is exactly what the result records. The working
   directory is a fresh empty temporary directory, removed afterwards.
   The script inherits the caller's environment plus four variables:
   `LLM_PRESERVER_PROMPT` (the `--prompt` text),
   `LLM_PRESERVER_ARCHIVE` (the archive root, absolute),
   `LLM_PRESERVER_PAIRING` (the pairing directory, absolute) and
   `LLM_PRESERVER_PRIMARY` (the primary file's absolute path), so one
   script works on hosts that mount the archive at different paths.
   <!-- assumption: a script file, not a command string: server-style
   engines (`llama-server` and similar) need start, wait,
   query, stop; the script's text is kept in the result -->

4. **The network is denied, or nothing runs.** On Linux the tool runs
   the script under bubblewrap (`bwrap`) with a new network namespace
   (only loopback, which is up, so an engine can serve on 127.0.0.1),
   a new PID namespace with its own `/proc`, a new session, and
   `--die-with-parent`. The filesystem, devices and user id are the
   caller's, so the GPUs and the archive mount are visible, except that
   the archive root is bind-mounted read-only: the script cannot write
   into the archive (ADR 0004 Consequences). The tool writes the result
   file itself, outside the sandbox. Before the
   script, the tool runs a probe in the same sandbox and refuses at
   exit 3, running nothing, unless the probe sees only the `lo`
   interface and cannot reach the host's container or D-Bus daemons
   (criterion 5). `bwrap` missing, or a sandbox that fails to start,
   is also exit 3 with a message naming the cause. The run itself uses
   bwrap's `--json-status-fd`, and so does the probe: when a run ends
   on its own and bwrap reported no `exit-code`, the sandbox did not
   start, so the run exits 3 and writes no result, rather than
   recording the script as failed. (bwrap writes `child-pid` before its
   mounts, so that line does not show the command ran; see the phase
   handoff.) On any other
   platform `pair test` refuses at exit 3. The tool never runs the
   script with the network up. <!-- assumption: bwrap is the one
   mechanism; it is a documented prerequisite, the tool does not
   install it (ADR 0004 rule 11). Checked 2026-12-11 on the owner's
   Linux GPU hosts, a current Ubuntu release: `unshare -rn` is blocked by the AppArmor
   user-namespace restriction, while bwrap 0.11.1 gives a namespace
   with only `lo`, no outbound TCP, no DNS, working loopback, and the
   GPUs visible -->

5. **No escape through a daemon.** A script that asks a host daemon
   to run work (`docker run`, `podman`, `systemd-run` over D-Bus)
   would run that work outside the sandbox, with the network. Inside
   the sandbox the tool masks the docker, containerd, podman, D-Bus
   (system and session), systemd manager, LXD, Incus and libvirt
   sockets, any `unix:` socket named by `DOCKER_HOST`,
   `CONTAINER_HOST`, `TMUX` or the D-Bus address variables, the docker
   client configuration directory (`$DOCKER_CONFIG`, else `~/.docker`,
   which holds docker contexts), and the tmux and screen socket
   directories (including `$TMUX_TMPDIR` and `$SCREENDIR`), so such a
   call fails and the test fails, rather than passing with the network
   up. `/run` as a whole stays visible, so the NVIDIA driver's helpers
   keep working. The docs
   name this limit: a route that runs its engine in a container
   cannot be tested as it runs today; it is tested by a script that
   runs the engine built from the pinned commit. The docs list
   exactly what is masked and say that any other daemon a script can
   reach is not.

6. **Checks before the run, all reported at once.** Like `pair add`,
   the tool collects every input problem before running anything: the
   pairing does not exist or is unreadable; the script is unreadable,
   empty, larger than 1 MiB, or not UTF-8; no or two `--expect-*`
   flags; a regex that does not compile; a bad `--timeout`; a prompt
   over 64 KiB (it travels in an environment variable; an empty prompt
   is allowed); a secret-scan hit in the
   script text or the prompt (the scanner `pair add` uses on launch
   text; the report names the input and line, never the value). Each
   listed model file must still be recorded with the SHA-256 the
   pairing pins (a `pull --replace` since the pairing changes it) and
   be on disk as a regular file of its recorded size; a changed,
   missing or resized file exits 5 (5 wins over 2), matching
   `pair add`. The platform, `bwrap` and probe checks of criterion 4
   run only when no input problem was found, so one run never reports
   both 2 and 3. A newer `pairing.json` exits 1 with an upgrade message.
   Faults of the archive as a whole (marker gate, not an archive) stop
   the run at once at exit 1.

7. **Outcome.** The test passes only when the script exits 0 and its
   stdout meets the match rule. Otherwise the outcome is `fail`
   (non-zero exit, or exit 0 with no match) or `timeout` (still
   running at `--timeout`). When the run ends, by any route, every
   process the script started is ended (the PID namespace dies with
   it). stdout and stderr are decoded as UTF-8, with undecodable bytes
   replaced. stdout is matched in full up to 16 MiB; past that the outcome
   is `fail` with reason `output too large`. <!-- assumption: 16 MiB
   bounds memory; a script is expected to print the answer on stdout
   and its logs on stderr -->

8. **The result file.** Every run that reaches the script writes
   `pairings/<owner>/<repo>/<id>/tests/<YYYYMMDDTHHMMSSZ>.json` (UTC
   start time; `-2`, `-3` on a same-second collision; created
   exclusively, written to a temporary name and renamed).
   `pairing.json` and `PAIRING.md` are never touched. The file holds:
   `schema_version` (1), `pairing_id`, `model_id`, `engine` (the
   pairing's engine `commit` reference, copied), `started_at`,
   `finished_at`, `outcome` (`pass`, `fail`, `timeout`), `reason` (one
   line, for a non-pass), `exit_code` (the script's, or null on
   timeout), `match` (`{kind, value}`), `prompt`, `script` (the text
   that ran), `stdout_tail` and `stderr_tail` (the last 64 KiB of each,
   with any line the secret scanner flags replaced by a redaction
   marker), `isolation` (`{mechanism: "bwrap", version}`),
   `tool_version` (the installed package version), and `platform`
   (`{os, machine}`; no host name). It may carry `min_reader_version` and is read the way
   spec 0034 reads a newer `pairing.json`. Failures are kept; a result
   is never rewritten or deleted by the tool.

9. **`--plan`.** Runs every check in criterion 6, the `bwrap` presence
   check and the sandbox probe, then stops. It writes nothing and runs
   no script. Its envelope says what would run (pairing, script size
   and SHA-256, match rule, timeout, isolation).

10. **Exit codes and envelope.** Schema `llm-preserver.pair.test/1`;
    `data` is `{pairing, plan, outcome, result_path, result}`:
    `pairing` is the qualified id; `plan` is `{pairing, script_bytes,
    script_sha256, match, timeout, isolation}`, filled on every run;
    `outcome`, `result_path` and `result` (the result file's content)
    are null for `--plan`. A refusal's `data` is `{problems: [...]}`,
    as for `pair add`. Exit 0: the test passed, or a `--plan`
    with nothing refused. Exit 5: the test ran and failed or timed out
    (the result is written). Exit 2, 1, 3 as in criteria 4 and 6.
    Exit 3 also when the result file cannot be written; the envelope
    still carries the result. Ctrl-C ends the script's processes,
    writes no result, and exits 130; SIGHUP and SIGTERM do the same and
    exit 129 and 143, as for `pull`. <!-- assumption: a failed test
    exits 5 (integrity: the archive's claim did not hold), so an agent
    cannot mistake it for success; `data.outcome` tells it apart from a
    resized file -->

11. **State is derived, never stored.** The pairing index reads each
    pairing's `tests/`. A pairing with any readable `pass` result is
    `proven`; otherwise `recorded`. The latest result is the one with
    the newest `started_at`. A later failure does not undo `proven`,
    and the latest result is still shown (ADR 0004 rule 9). An
    unreadable or newer result file counts toward nothing and is
    reported as such, never as a failure.

12. **Where the state shows.**
    - `status`'s pairing column: `<id> proven` or `<id> recorded`,
      plus `, last test failed <date>` when the latest result is not a
      pass (a timeout included), plus the existing `, closure
      incomplete`. When the newest pairing is not proven but an older
      pairing of the same model is, the cell adds `, <older id>
      proven` (the newest such pairing), so a correction recorded as a
      new pairing does not hide a model's proven route.
    - `show MODEL_ID`: each pairing line gains its state, and a line
      for the latest test: `last test: <outcome> <date> (<n>
      results)`, or `last test: none`, with `, <n> unreadable` added
      when some results could not be read.
    - `show URL` (a source): the state word only.
    - `pair list` (text and `--json`): `state` becomes `proven` or
      `recorded`; each entry gains `tests: {count, latest: {file,
      started_at, outcome} | null, unreadable: [...]}`, where `count`
      counts readable results only; `tests` is null for an unreadable
      or newer pairing.

13. **Docs.** `docs/cli.md` gets a `pair test` section: the sandbox and
    its prerequisite, the daemon limit, writing a test script (with a
    worked `llama-server` example that starts the server, waits for
    it, sends `$LLM_PRESERVER_PROMPT` to 127.0.0.1, prints the answer,
    and stops), the result file, exit codes, and the note that the
    GPUs must be free (stop the route's service first). The example
    prints the engine's path and version on stdout before the answer,
    so the result records which binary ran. The docs say what a pass
    shows: the declared script answered offline and met the rule; its
    text is kept so a reader can check what it loaded and ran.
    `docs/data-structures.md` documents the result file. TODO.md's
    smoke-test and offline-load-test items close.

## Non-goals

- **Checking which binary ran.** The tool records the pairing's engine
  commit; it cannot tell whether the script's engine was built from
  it (engines here come from release feeds, FetchContent builds and
  containers, not only checkouts). The result is evidence that the
  declared script loaded the archived files offline and answered, not
  a build-provenance proof. Building the engine at the commit stays
  the human's or agent's job (ADR 0004 rule 11).
- **Re-hashing the model files** before the run. The size check
  matches `pair add`; `verify` is where hashes are checked, and
  re-hashing hundreds of GB on every test is not worth it.
- **Stopping or starting services**, freeing GPUs, or installing
  `bwrap`, drivers or engines.
- **macOS and Windows sandboxing.** The engines this archive pairs run
  on Linux GPU hosts; other platforms refuse at exit 3.
- **Scheduled or repeated tests**, and more than one match rule per
  run.
- **`verify` reading test results.** They are evidence, not hashed
  archive content; `verify` keeps ignoring `tests/`.
- **Marking a pairing superseded** (TODO item added on this branch).
- **Changing CI.** The live `bwrap` tests skip where `bwrap` is absent
  or user namespaces are blocked (macOS, likely the CI runner); they
  run on the owner's Linux GPU host as the live check owed before the
  spec is called shipped.

## Notes

- The archive's real pairings will need GPU time to test: a route's
  service holds the GPUs, so the human stops it for the test. The
  container-based llama.cpp routes cannot be tested as
  they run (criterion 5); their engine commit is archived, so a local
  build at that commit is the testable path.
- Likely > 5 files (a result model, the runner, the sandbox, the CLI
  command, the index, `status`/`show`/`pair list`, docs), so the plan
  needs the human's go-ahead on file count (AGENTS.md).
- Unprivileged `unshare --net` is not a fallback: it fails on the
  owner's hosts (a current Ubuntu release) under the default AppArmor
  restriction.

## External references

Retrieved in-session 2026-12-11.

- **bubblewrap 0.11.1** (`bwrap --version` and `bwrap --help` on the
  owner's Linux host; distribution package of bwrap 0.11.1,
  homepage https://github.com/containers/bubblewrap). Flags used:
  `--unshare-net`, `--unshare-pid`, `--proc DEST`, `--dev-bind SRC
  DEST`, `--die-with-parent`, `--new-session`, `--ro-bind`/`--tmpfs`
  for masking. bubblewrap is LGPL-2.0-or-later; it is invoked as an
  external program, nothing is copied from it. Criteria 4, 5. Re-fetch
  the upstream man page (`bwrap.xml` in that repo) at implement time
  and pin it in the code comment, per the provenance rule.

## Approved implementation plan

**Approved:** 2026-12-11

Decisions resolved at approval (Brian, "approve with the
recommendations"): read-only archive in the sandbox, yes (criterion 4);
other host daemons, option (a), tmux and screen socket directories
masked (criterion 5); CI, unchanged (non-goals). The planner's gap
assumptions were accepted as written and folded into criteria 6, 7, 8,
10 and 12. The plan below is the planner's output with its content
unchanged and its lists compacted into fewer lines; its three
`[DECISION NEEDED]` items are settled as stated here.

# Plan: spec 0035 — `pair test`, the offline load test

## Spec read-back
`pair test OWNER/REPO/ID` runs a user-supplied bash script once, under bubblewrap on Linux (no network but loopback, its own PID namespace, docker/containerd/podman/D-Bus sockets masked), refusing at exit 3 everywhere else. It matches stdout against one declared rule (substring or `re.search`), and writes a versioned result file into the pairing's `tests/` directory, pass or fail, never touching `pairing.json`. All input problems are collected up front (exit 2, or 5 for missing/resized model files); the sandbox probe must pass (exit 3). A failed or timed-out test exits 5. "Proven" (any readable pass) and the latest result are derived on every read and shown by `status`, `show`, and `pair list`.

- Gap: criterion 6 checks only the path's recorded *size*, but the pairing pins each file by SHA-256; after `pull --replace` the path holds different bytes. — Assumed: if the record's SHA-256 for that path no longer equals the pin, that file is a code-5 problem ("changed since the pairing; run verify").
- Gap: no prompt size limit, but it travels as an env var (Linux caps one env string at ~128 KiB, `E2BIG`). — Assumed: prompt > 64 KiB is refused at exit 2; empty prompt allowed.
- Gap: script encoding unstated. — Assumed: must be UTF-8 (as `--launch-file` is); stdout/stderr decoded UTF-8 with `errors="replace"` before matching.
- Gap: order of input checks vs sandbox check. — Assumed: input checks first; platform/bwrap/probe run only when no input problem was found, so a run never mixes 2 and 3.
- Gap: `data.pairing` and `data.plan` shapes. — Assumed: `pairing` = the qualified id string; `plan` = `{pairing, script_bytes, script_sha256, match, timeout, isolation}`, filled on every run; `outcome`/`result_path`/`result` null for `--plan`.
- Gap: does "last test failed" cover `timeout`? — Assumed: yes, any latest non-pass.
- Gap: `show` with no results. — Assumed: `  last test: none`; with unreadable results, `, N unreadable` appended.
- Gap: `tests.count` with unreadable files. — Assumed: counts readable results only; `tests` is null for an unreadable/newer pairing.
- Gap: `show URL` (`show_source.py`) also prints `recorded`. — Assumed: its state word becomes `proven`/`recorded` for consistency; no test line there.
- Gap: `platform` shape is prose only. — Assumed: `{"os": platform.system(), "machine": platform.machine()}`.
- Gap: `tool_version` source — nothing in code reads the package version today. — Assumed: `importlib.metadata.version("llm-preserver")`.
- Gap: SIGTERM/SIGHUP unmentioned. — Assumed: same as Ctrl-C (no result, processes ended), exiting 143/129 via the existing `run_command` unwind.

## Files to touch
No marker bump: `tests/` is new optional content older tools ignore; result `schema_version` 1; new envelope schema `llm-preserver.pair.test/1`. Brian approved >5 files in the spec.

New — package `src/llm_preserver/loadtest/` (no module named `test_*` and no class `Test*`, or pytest would try to collect them):
- `__init__.py` (~15) docstring only.
- `request.py` (~90) `PairTestRequest` (inputs), `PairTestReport` (`to_dict()` = envelope `data`, `exit_code`).
- `checks.py` (~190) criterion 6: parse qualified id (refuse `.`/`..`/separators in the id), `load_pairing` (`PairingNewerError` raises `SourceArchiveError`, exit 1; other read failure is a problem), script readable/non-empty/≤1 MiB/UTF-8, exactly one `--expect-*`, regex compiles, `timeout > 0`, prompt ≤64 KiB, secret scan on script and prompt, each paired file via `RecordBook`+`find_file_entry` (pin equals record SHA, then size). Returns a checked test or raises `PairingRefusedError`.
- `masks.py` (~80) `socket_masks(env, uid, exists)`, pure: existing paths among `/run/docker.sock`, `/var/run/docker.sock`, `/run/containerd/containerd.sock`, `/run/podman/podman.sock`, `$XDG_RUNTIME_DIR/{docker.sock,podman/podman.sock,bus,systemd/private}`, `/run/systemd/private`, `/run/dbus/system_bus_socket`, and any `unix:` path in `DOCKER_HOST`, `CONTAINER_HOST`, `DBUS_SESSION_BUS_ADDRESS`, `DBUS_SYSTEM_BUS_ADDRESS`; de-duplicated by realpath (`/var/run` → `/run`). Not all of `/run`, so `nvidia-persistenced` keeps working.
- `sandbox.py` (~190) `Sandbox` protocol (`isolation` dict, `wrap(command, cwd) -> argv`); `bwrap_argv(...)` pure (`--dev-bind / / --proc /proc --unshare-net --unshare-pid --new-session --die-with-parent`, then `--ro-bind /dev/null <sock>` per mask, `--chdir`); `open_sandbox(*, system=sys.platform, which=shutil.which, run=...)` — non-Linux refusal, bwrap missing, `bwrap --version`, runs the probe, raises `SourceEnvError` (exit 3) naming the cause.
- `probe.py` (~90) `PROBE_CODE` run as `sys.executable -I -c` inside the same sandbox: reports `socket.if_nameindex()` and which mask paths accept a `connect()`; `judge_probe(stdout) -> list[str]` (non-`lo` interface, reachable socket, unparseable output = sandbox did not start). Uses `if_nameindex`, not `/sys/class/net` (host sysfs shows host interfaces).
- `runner.py` (~180) `run_script(argv, cwd, env, timeout) -> RunOutcome`: `Popen(start_new_session=True)`, stdin `/dev/null`, two drain threads (stdout kept to 16 MiB + overflow flag + rolling tail; stderr 64 KiB tail), `killpg(SIGKILL)` on timeout and on any `BaseException` then re-raise — the `sources/git.py::_run` pattern, via a `getattr(os, "killpg")` binding per the platform-API rule.
- `redact.py` (~70) `redact_tail(name, text)`: `scan_text`, replace each flagged physical line with a marker; a PEM finding redacts BEGIN..matching END.
- `store.py` (~110) `write_result(pairing_dir, result)`: refuse symlinked `tests/`; name `<YYYYMMDDTHHMMSSZ>[-N].json`; claim the name with `O_CREAT|O_EXCL`, write content to `tests/.tmp-<pid>`, fsync, rename over the claimed name (no hard links — CIFS). `SourceEnvError` (exit 3).
- `run.py` (~200) `run_pair_test(root, request, *, plan, opener=None)`: write gate + layout (exit 1) → checks → sandbox → `--plan` stop → private temp dir with the script copy and a separate empty cwd → run → judge → build result → write; on write failure, the report keeps the result and exits 3. `opener` None resolves `loadtest.sandbox.open_sandbox` at call time (test seam).

New — `src/llm_preserver/pairings/`:
- `result_file.py` (~150) `RESULT_SCHEMA_VERSION = 1`, `PairTestResult`, `MatchRule {kind, value}`, `Isolation`, `load_result(path)` (size cap 16 MiB, `reader_verdict` handling as `load_pairing`), canonical `to_json_text()`. Lives here because the index reads it.
- `result_history.py` (~110) `ResultHistory {count, latest, unreadable, proven}`, `read_history(pairing_dir)`; latest = newest `started_at`, tie by name; skips dot entries.

New — `src/llm_preserver/cli/pair_cmd/loadtest.py` (~150) the `pair test` command; plain `int`/`str` options so validation stays in the library and is collected; `Outcome` via `run_command`.

Changed:
- `pairings/index.py` (233 → ~250) `IndexedPairing.tests: ResultHistory` (empty default); `scan_pairings(root, *, closure, tests=False)` — `remove`/`verify` keep the cheap scan.
- `pairings/checks.py` (177 → ~185) `_check_on_disk` → public `check_on_disk`; `check_secrets` takes a `remedy` text (so `pair test` does not say "a recorded pairing can never be edited").
- `cli/pair_cmd/__init__.py` import `loadtest`; docstring.
- `cli/pair_cmd/list_cmd.py` (126 → ~155) `state` proven/recorded; `tests: {count, latest: {file, started_at, outcome}|null, unreadable}`; one text line for the latest test.
- `cli/status_sources.py` (192 → ~205) `read_pairings` scans with `tests=True`; `pairing_cell` → `<id> proven|recorded[, last test failed <date>][, closure incomplete]`.
- `cli/show_cmd.py` (164 → ~180) state word + `  last test: <outcome> <date> (<n> results)` line.
- `cli/show_source.py` (131 → ~133) state word.
- Docs: `docs/cli.md` (new `### pair test` section — sandbox, bwrap prerequisite, daemon limit, worked `llama-server` script, result file, exit codes, freeing GPUs; update pair list (stale line 2173), status, show, the `--json`/exit tables); `docs/data-structures.md` (result-file section; replace "Spec 0035 adds a `tests/` subdirectory … this tool ignores it" at 423-424 and "until spec 0035" at 491-492; version-table row); `README.md` (lines 7, 24, 79-84); `TODO.md` (close smoke-test and offline-load-test items).
- Close-out: this spec (approved plan, then `shipped`), `AGENTS.md` open-work block, `docs/session-notes.md`.

Superseded tests: none — a pairing with no `tests/` stays `recorded`, so existing `recorded` asserts (e.g. `test_forward_compat_readers.py:88,135`, `test_cli_status_*`, `test_cli_pair.py`) hold. Existing pair/status test files are 214-273 lines, so all new tests go in new files.

## Order of operations
Each pass: `/test-first` (red shown) → implement → `/review-check`.

**Pass 1 — thin end-to-end `pair test` under the real sandbox.**
1. Tests: `tests/loadtest_shapes.py` (shelf + one recorded pairing, a test-only `PassthroughSandbox` and `fake_opener`, script writer); `tests/test_loadtest_sandbox.py` (any OS: `bwrap_argv` flags and order; `socket_masks` per named daemon path, env-named `unix:` path, realpath dedupe, absent paths skipped; `open_sandbox` refusals — darwin → 3, `which` None → 3 naming bwrap, probe reports `eth0` → 3, probe reports reachable socket → 3, garbage → 3; version parse); `tests/test_loadtest_run.py` (criterion 3: four env vars absolute, fresh empty cwd removed after, recorded script == what ran; criterion 7: pass, non-zero → fail, exit 0 no match → fail, timeout → `timeout` with `exit_code` null, background child killed at timeout (fake sandbox: process group); criterion 8: written file fields, `pairing.json`/`PAIRING.md` byte-identical after); `tests/test_cli_pair_test.py` (wiring only: envelope schema + `data` keys, exit 0 and 5, same code text vs `--json`, opener patched to raise → 3).
2. Implement `result_file`, `masks`, `sandbox`, `probe`, `runner`, `store`, minimal `checks` (pairing + script), `run`, CLI. Fetch `bwrap.xml` in-session and pin it in a `sandbox.py` header comment (provenance rule; LGPL, consult only, nothing copied); confirm flag spellings and whether `--json-status-fd` can tell a sandbox that failed to start (exit 3, no result) from a script exit 1.
3. Live smoke run on a Linux host with bwrap (see Risks).

**Pass 2 — every check, plan, output limits, failure paths.**
1. Tests: `tests/test_loadtest_checks.py` (criterion 6: one refusal listing every problem kind once — missing pairing, unreadable/empty/>1 MiB script, no/two `--expect-*`, bad regex, `timeout <= 0`, oversized prompt, secret in script and in prompt naming input and line with no value; missing or resized file → 5 and 5 wins over 2; record SHA ≠ pin → 5; newer `pairing.json` → 1; marker gate → 1); `tests/test_loadtest_result_write.py` (`-2`/`-3` same-second collision; 64 KiB tails and redacted lines incl. a PEM block; 16 MiB overflow → `fail` "output too large"; `--plan` writes nothing, runs no script (script touches a sentinel), reports its `plan` fields; result write failure → 3 with result in report; runner seam raising `KeyboardInterrupt` → no file and child killed).
2. Implement full `checks`, `redact`, plan mode, overflow and write-failure handling.

**Pass 3 — derived state and where it shows.**
1. Tests: `tests/test_pairings_result_history.py` (criterion 11: any readable pass → proven; later fail keeps proven and is latest; newest `started_at` wins; unreadable and beyond-reach newer counted toward nothing and listed; newer-within-`min_reader_version` counts); `tests/test_cli_pairing_proven.py` (criterion 12, one wiring test each: `status` cell, `show MODEL_ID`, `show URL`, `pair list` text and `--json` `tests`; `verify` still exits 0 with a junk `tests/` file present).
2. Implement `result_history`, index flag, the four renderers.

**Pass 4 — docs sweep and close-out** (files above); grep `docs/`, `README.md`, `TODO.md` for `0035`, `smoke`, `proven`, `recorded`.

**Live-bwrap tests** (written in pass 1, extended in pass 2): `tests/test_loadtest_bwrap_live.py`, module skipped unless `sys.platform == "linux"`, `bwrap` on PATH, and `bwrap --dev-bind / / --unshare-net true` succeeds (module-level `skipif`, not a new marker — `--strict-markers` would need a pyproject edit). Covers: probe passes and `/proc/net/dev` shows only `lo`; a loopback server answers; a unix socket named by `DOCKER_HOST` is unreachable; a `setsid` grandchild does not outlive the timeout (sentinel file, since PIDs are namespaced); a full pass run. Its docstring states that macOS dev machines and CI where bwrap is absent or userns is blocked skip it, so the sandbox there is covered only by the argv/mask/probe-judge unit tests.

## Risks / open questions
- [DECISION NEEDED] **Read-only archive inside the sandbox.** ADR 0004's Consequences say the test must be bounded with "no writes into the archive"; the spec says the filesystem is "the caller's". Recommend adding `--ro-bind <archive> <archive>` after `--dev-bind / /` (one argv entry, no file-list change; the tool writes the result outside the sandbox). Confirm, or keep read-write as specced.
- [DECISION NEEDED] **Other host daemons that run commands.** A running tmux server (`/tmp/tmux-<uid>/`), screen (`/run/screen/`), or the user systemd manager can run work outside the sandbox; systemd is covered by masking `$XDG_RUNTIME_DIR/systemd/private` + the bus. The spec names only container and D-Bus daemons. Options: (a) also mask the tmux/screen socket dirs with a tmpfs (cheap), (b) name the limit in docs/cli.md only. Recommend (a). `sudo`/`at`/`crontab` are blocked by bwrap's no-new-privs.
- [DECISION NEEDED] **CI.** Recommend no `ci.yml` change: installing `bubblewrap` on the runner needs Brian's explicit approval, and the live tests may still skip under the runner's AppArmor userns setting. The live tests then run on the owner's GPU host as the owed live check. Alternative: an `apt-get install bubblewrap` step, accepting it may skip anyway.
- Release: adding a command implies the next MINOR under the release scheme; the plan does not touch the `pyproject.toml` version — tagging stays Brian's.
- Sandbox-failed-to-start vs script-failed: unless `--json-status-fd` confirms the child started, a bwrap setup failure after a passing probe would be recorded as a script failure.
- Exclusive create via O_EXCL claim + rename leaves an empty file if the process crashes; it reads as an unreadable result (listed, never counted as a failure).
- Process cleanup relies on SIGKILL to bwrap → `--die-with-parent` → PID namespace dying; in the test-only passthrough sandbox it is the process group only, so a `setsid` child can escape there — only the live tests prove cleanup across `setsid`.
- The redaction marker is a scan of tails, not a guarantee; the scanner's documented misses apply to engine logs too.
- Pytest collection hazard: nothing in `src/` may be named `test_*` or `Test*` — hence `loadtest/` and `PairTestResult`.
- Scope: `show URL` gets the state word, which the spec does not explicitly name (one line). Brian already approved >5 files.

## Out of scope (won't touch)
- Checking which binary ran, re-hashing model files, applying patches.
- Starting/stopping services, installing bwrap.
- macOS/Windows sandboxing, scheduled tests, more than one match rule.
- `verify` reading `tests/`; `remove`/`verify` scans keep `tests=False`.
- Marking a pairing superseded.
- Any archive marker bump.
- `.github/workflows/ci.yml` and `pyproject.toml` (unless a decision above changes that).

## Phase handoff

**Pass 1 test-first (2026-12-11).** New: `tests/loadtest_shapes.py`,
`tests/test_loadtest_sandbox.py`, `tests/test_loadtest_run.py`,
`tests/test_cli_pair_test.py`, `tests/test_loadtest_bwrap_live.py`.
Scope audit clean (only those five paths changed). Red confirmed
independently: every module fails with `ModuleNotFoundError` on
`llm_preserver.loadtest` or `llm_preserver.pairings.result_file`, both
planned; the live module skips on macOS (6 skipped) and is checked on a
Linux host with bwrap after implementation. Rejected-value search for
`until spec 0035`, `spec 0035 adds`, `0035` across `src/`, `tests/`,
`docs/cli.md`, `docs/data-structures.md`, `README.md`: nine docstring
and doc lines saying `recorded` "until spec 0035"
(`verify/pairings.py:10`, `cli/status_sources.py:5`,
`cli/pair_cmd/list_cmd.py:5`, `tests/test_verify_pairings.py:7`,
`tests/test_cli_status_pairings.py:6`, `docs/data-structures.md:423,492`,
`docs/cli.md:2173,2327`), left for the pass 3 and pass 4 updates. No
assertion pins a changed value: a pairing with no `tests/` stays
`recorded`.

**Pass 1 implemented (2026-12-11).** `pairings/result_file.py`,
`loadtest/{__init__,request,masks,probe,sandbox,runner,store,checks,run}.py`,
`cli/pair_cmd/loadtest.py`; `cli/pair_cmd/__init__.py` imports it.
Gate green on macOS (lint, format, mypy, `mypy --platform linux`, 3527
passed, 11 skipped). On a Linux GPU host with bwrap 0.11.1, as an
unprivileged user, the four pass-1 modules ran 55 passed, 0 skipped,
including the six live sandbox tests. `bwrap.xml` (fetched, pinned in
`sandbox.py`): `--json-status-fd` reports `child-pid` once the child
starts, so a sandbox that fails to start could be told apart from a
script exit 1; not implemented (plan risk stands). The real-archive
smoke run waits for the owner (needs a freed GPU and writes into the
archive). Pass-2 items already partly in place: exactly one
`--expect-*`, regex compiles, `--plan` stops before the run.

**Pass 2 test-first (2026-12-11).** New: `tests/test_loadtest_checks.py`,
`tests/test_loadtest_archive_checks.py`, `tests/test_loadtest_result_write.py`,
`tests/test_loadtest_redact.py`; `tests/loadtest_shapes.py` extended.
Scope audit clean. Red confirmed independently: 17 failed, 24 already
green from pass 1, plus `ModuleNotFoundError` on the planned
`loadtest.redact`. Reds are behavior assertions (`DID NOT RAISE`, value
mismatches) and one product `FileExistsError` from today's store on a
same-second name, the missing `-2` behavior. Rejected-value search
(`never be edited`, `_check_on_disk`, `check_secrets` in tests): no
assertion pins `pair add`'s remedy text or the private name. A paired
path the record no longer lists counts as changed since the pairing
(criterion 6, exit 5).

**Pass 2 implemented (2026-12-11).** New `loadtest/paired_files.py`
(split from `checks.py` to stay small) and `loadtest/redact.py`;
`loadtest/{checks,run,request,store}.py`, `cli/pair_cmd/loadtest.py`,
`pairings/{checks,add}.py` changed (`check_on_disk` public;
`check_secrets(..., remedy=)`, `pair add`'s text unchanged). A prompt
that is not UTF-8 is a code-2 problem (needed for the size check).
Gate green on macOS (3578 passed, 11 skipped); on the Linux host the
pair-test, live sandbox, `pair add` and `pair` CLI suites ran 130
passed. Open for review: Ctrl-C under `pair test` prints the shared
`run_command` wording "nothing after the last fetch ran", written for
`sources`.

**Pass 3 test-first (2026-12-11).** New: `tests/test_pairings_result_history.py`,
`tests/test_cli_pairing_proven.py`; `tests/loadtest_shapes.py` gains
result-planting helpers. Scope audit clean. Red confirmed: 11
behavior-level failures in the CLI file (`recorded` where `proven` or a
`last test` line is due) and `ModuleNotFoundError` on the planned
`pairings.result_history`. Rejected-value search (`recorded` asserts,
status cell, show pairing lines, `until spec 0035`): every existing
`recorded` assert is on a pairing with no `tests/` (or junk only), which
stays `recorded`; no conflict. Settled at implementation: a
same-`started_at` tie goes to the later collision name (plain, `-2`,
`-3` by number, not string order); `pair list` text uses `show`'s
`last test:` wording; `1 result` is singular; dates are the UTC
`started_at` date.

**Pass 3 implemented (2026-12-11).** New `pairings/result_history.py`;
`pairings/index.py` (`scan_pairings(..., tests=False)`,
`IndexedPairing.tests`), `cli/status_sources.py` (cell, shared
`last_test_line`), `cli/show_cmd.py`, `cli/show_source.py`,
`cli/pair_cmd/list_cmd.py`, and stale docstrings in
`verify/pairings.py` and two test modules (docstrings only). A
symlinked or unlistable `tests/` reads as one unreadable entry. Gate
green: 3603 passed, 11 skipped. Also fixed: `pair test` caught Ctrl-C,
SIGTERM and SIGHUP through the shared `sources` wording ("nothing after
the last fetch ran"); the command now says the test script's processes
were ended and no result was written (new test in
`tests/test_cli_pair_test.py`, red then green). Docs sweep (pass 4)
next.

**Docs sweep and review round 1 (2026-12-11).** Docs: `docs/cli.md`
(`pair test`, sandbox, script writing with a cited `llama-server`
example, results, `--json`/exit tables, status/show/pair list),
`docs/data-structures.md` (result file), `README.md`. Spec text made
generic (no engine or host-OS specifics). Reviewer and adversarial
reviewer ran on the full change set; applied, each red then green:
symlinked archive root passed to bwrap resolved (reproduced on the
Linux host: a symlink bind destination fails); result temp file from
`mkstemp` with the claimed name's mode (supersedes the plan's
`tests/.tmp-<pid>`); script read capped by a bounded read, not
`stat`; `OSError` starting the run is "cannot start the test" at 3;
pairing ids starting with `.` refused; a passing script's background
child pinned as killed; interrupt text "any test processes were
ended and no result was written"; one redundant test removed. Gate
green on macOS (3612 passed, 12 skipped); full suite on the Linux host
with bwrap 3608 passed, 16 skipped (platform skips only; the seven
live sandbox tests ran), after one rerun of the known flaky
`test_hf_rate_burst` (TODO.md Hardening). Five `[ask-user]` findings
await the owner: status hiding an older proven pairing, a sandbox
start failure after the probe recorded as a fail, the daemon mask list
versus the docs' claim, an empty match value, and what a pass proves
(prompt echo).

**Round-2 decisions implemented (2026-12-11).** Owner approved the five
recommendations; criteria 2, 4, 5, 12, 13 updated first. New
`loadtest/status_fd.py`; `loadtest/{checks,masks,sandbox,runner,run}.py`,
`pairings/index.py` (`latest_proven`), `cli/status_sources.py`, docs.
One existing test's prompt changed from `Say "answer: 4"` to `Say
"answer: N"` (it now trips the prompt-match refusal; intent unchanged).
The live sandbox-start test caught a wrong assumption the unit fakes
shared: bwrap 0.11.1 writes `child-pid` before its mounts, so the line
comes even when setup fails; only `exit-code` shows the command ran
(checked on the Linux host for exit 0, exit 7, SIGKILL and a failed
mount). The check is now "ended on its own with no `exit-code`"; a
timed-out run is still judged `timeout`. Fake fixed to mirror bwrap,
new case red then green. Gate green on macOS (3665 passed, 13
skipped); Linux host: 8 of 8 live sandbox tests pass, full suite 3661
passed with the one known flaky `test_hf_rate_burst` control failing
(untouched by this branch; fails 3 of 4 runs there on its own).

**Review round 2 (2026-12-11).** Adversarial re-review of the round-2
changes: no logic defects; fixed docs that claimed more than a pass
shows (README, `docs/cli.md` intro and section opening, the loopback
bullet), docstrings still naming `child-pid`, `StartStatus.child_pid`
dropped and parser tests retargeted to `exit-code` (malformed values
read as absent), the probe now runs with the same status pipe and
refuses at 3 without an `exit-code` line (so `--plan` checks what the
run depends on; red then green), and two live cases (a script that
answers then exits 7 is a recorded `fail`; a passing script's
background child is ended promptly). Criterion 4 reworded to name
`exit-code`, matching the live finding. Gate green on macOS (3668
passed, 15 skipped); Linux host: 10 of 10 live sandbox tests pass,
full suite 3666 passed with the known flaky control deselected.
Close-out check reports only the expected close-out items (status
flip, TODO `## Shipped` entry). Still owed before calling it shipped:
one `pair test` against a real pairing on the owner's archive.
