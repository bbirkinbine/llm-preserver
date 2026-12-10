// Pi lifecycle adapter for agentic-scaffold.
//
// Source contracts:
// - Pi extension API: https://pi.dev/docs/extensions (retrieved 2026-10-05,
//   MIT repository documentation)
// - pi-subagents 0.76.1: https://github.com/nicobailon/pi-subagents
//   (retrieved 2026-10-05, MIT). It is configured separately in
//   .pi/settings.json; this adapter never selects a provider or model.
//
// The shell scripts under .agentic/hooks and .agentic/toolchain.sh remain the
// policy authority. This file only translates Pi lifecycle events into their
// existing payloads and result semantics.

import { spawn } from "node:child_process";
import { randomUUID } from "node:crypto";
import { access, readFile } from "node:fs/promises";
import os from "node:os";
import path from "node:path";

const MAX_OUTPUT = 1024 * 1024;
// .agentic/goal.sh starts every unattended-goal block reason with this.
const GOAL_REASON_PREFIX = "Unattended goal:";
const SENSITIVE_PATH = /(^|\/)(\.env(?:\.[^/]*)?|[^/]+\.(?:pem|key))$/i;
const SENSITIVE_COMMAND = /(^|[\s"'])(?:\.\/?|[^\s"']*\/)?(?:\.env(?:\.[^\s"']*)?|[^\s"']+\.(?:pem|key))(?=$|[\s"';&|<>])/i;
const SENSITIVE_GREP_RESULT = /(^|\n)(?:\.\/)?(?:[^:\n]*\/)?(?:\.env(?:\.[^/:\n]*)?|[^/:\n]+\.(?:pem|key))(?=[:-]\d+[:-])/i;

// SSH private keys in the user's home directory, matching the Claude
// `Read(~/.ssh/id_*)` rules and the Codex profile's `"~/.ssh"` table: `id_*`
// files directly in ~/.ssh. `*.pem` and `*.key` are denied everywhere by the
// patterns above. config, known_hosts, and a project-local .ssh (a test
// fixture, say) stay readable, as in those clients.
// macOS and Windows disks ignore case by default, so ~/.SSH/ID_RSA opens the
// same file there.
const CASE_INSENSITIVE_FS = process.platform === "darwin" || process.platform === "win32";
const HOME_SSH = path.join(os.homedir(), ".ssh");
const SSH_KEY_NAME = /^id_/i;
// Matches an id_* path under ~/.ssh, $HOME/.ssh, ${HOME}/.ssh, or the literal
// home path, quoted or not ("$HOME"/.ssh/id_rsa, ~/".ssh"/id_rsa), after a
// word, redirect, or subshell start.
const HOME_SSH_KEY_COMMAND = new RegExp(
  `(?:^|[\\s"'=:<(])["']?(?:~|\\$HOME|\\$\\{HOME\\}|${escapeRegExp(os.homedir())})["']?/["']?\\.ssh["']?/["']?id_`,
  "i",
);

function escapeRegExp(text) {
  return text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

// resolveToolPath resolves a tool path the way Pi's tools do: an optional
// leading @, ~ for the home directory, and relative paths against cwd.
function resolveToolPath(candidate, cwd) {
  let file = candidate.startsWith("@") ? candidate.slice(1) : candidate;
  if (file === "~") file = os.homedir();
  else if (file.startsWith("~/")) file = path.join(os.homedir(), file.slice(2));
  return path.resolve(cwd, file);
}

function foldCase(file) {
  return CASE_INSENSITIVE_FS ? file.toLowerCase() : file;
}

function isHomeSshKey(resolved) {
  return foldCase(path.dirname(resolved)) === foldCase(HOME_SSH) && SSH_KEY_NAME.test(path.basename(resolved));
}

function isSensitivePath(candidate, cwd) {
  return SENSITIVE_PATH.test(candidate) || isHomeSshKey(resolveToolPath(candidate, cwd));
}

function isSensitiveCommand(command) {
  return SENSITIVE_COMMAND.test(command) || HOME_SSH_KEY_COMMAND.test(command);
}

// Pi's grep prints match paths relative to the search directory, so a search
// rooted at an ancestor of ~/.ssh reports a key as, for example,
// ".ssh/id_ed25519:1: ...". Returns the prefix such a line starts with, or
// null when the search cannot reach ~/.ssh.
function homeSshKeyGrepPrefix(searchPath) {
  const rel = path.relative(foldCase(searchPath), foldCase(HOME_SSH));
  if (!rel || rel.startsWith("..") || path.isAbsolute(rel)) return null;
  return `${rel.split(path.sep).join("/")}/id_`;
}

function textContent(text) {
  return [{ type: "text", text }];
}

async function exists(file) {
  try {
    await access(file);
    return true;
  } catch {
    return false;
  }
}

async function projectRoot(cwd) {
  if (await exists(path.join(cwd, ".agentic"))) return cwd;
  const result = await run("git", ["rev-parse", "--show-toplevel"], cwd, "");
  return result.code === 0 && result.stdout.trim() ? result.stdout.trim() : cwd;
}

function run(command, args, cwd, input) {
  return new Promise((resolve) => {
    const child = spawn(command, args, { cwd, stdio: ["pipe", "pipe", "pipe"] });
    let stdout = "";
    let stderr = "";
    let truncated = false;

    const collect = (current, chunk) => {
      if (current.length >= MAX_OUTPUT) {
        truncated = true;
        return current;
      }
      const next = current + chunk.toString();
      if (next.length <= MAX_OUTPUT) return next;
      truncated = true;
      return next.slice(0, MAX_OUTPUT);
    };

    child.stdout.on("data", (chunk) => { stdout = collect(stdout, chunk); });
    child.stderr.on("data", (chunk) => { stderr = collect(stderr, chunk); });
    child.on("error", (error) => resolve({ code: 127, stdout, stderr: `${stderr}${error.message}` }));
    child.on("close", (code) => {
      const suffix = truncated ? "\n[agentic-scaffold: hook output truncated]\n" : "";
      resolve({ code: code ?? 1, stdout: stdout + suffix, stderr: stderr + suffix });
    });
    // A hook may exit without reading its input (branch-check.sh does). The
    // write then fails with EPIPE, and an unhandled stream error crashes the
    // host process. The exit code and output above still decide the result.
    child.stdin.on("error", () => {});
    child.stdin.end(`${input}\n`);
  });
}

async function runHook(root, name, args = [], payload = {}) {
  const script = path.join(root, ".agentic", "hooks", name);
  if (!(await exists(script))) return { missing: true, code: 0, stdout: "", stderr: "" };
  const result = await run("bash", [script, ...args], root, JSON.stringify(payload));
  return { missing: false, ...result };
}

async function hookMode(root) {
  const state = path.join(root, ".agentic", "scaffold-state");
  try {
    const content = await readFile(state, "utf8");
    return {
      strict: /^STRICT_HOOKS=1$/m.test(content),
      noStop: /^NO_STOP_GATE=1$/m.test(content),
    };
  } catch {
    return { strict: false, noStop: false };
  }
}

function appendHookFailure(event, label, result) {
  const detail = [result.stderr.trim(), result.stdout.trim()].filter(Boolean).join("\n");
  const suffix = `\n\n[agentic-scaffold ${label} failed${detail ? `]\n${detail}` : "]"}`;
  const content = [...event.content];
  const last = content.at(-1);
  if (last?.type === "text") {
    content[content.length - 1] = { ...last, text: `${last.text}${suffix}` };
  } else {
    content.push(...textContent(suffix.trimStart()));
  }
  return { content, isError: true };
}

export function registerAgenticHooks(pi, { parentLifecycle = true } = {}) {
  let stopContinuationUsed = false;
  let sessionStartContext = "";
  // Pi's Stop payload has no session_id; one per extension instance lets
  // .agentic/goal.sh bind an unattended goal to the session that runs it.
  const sessionId = `pi-${randomUUID()}`;

  // Claude Code and Codex add SessionStart hook output to the model's
  // context; a Pi notification reaches only the human. Keep the output and
  // add it to the session's first user-started run as a hidden custom
  // message, so the agent sees the same warnings. A local phase handoff
  // (AGENTIC_HANDOFF=1, set by delegate-run.sh) gets none: its prompt carries
  // the scope rules, and a headless model told to ask the human would stall.
  if (parentLifecycle) pi.on("session_start", async (_event, ctx) => {
    const root = await projectRoot(ctx.cwd);
    const result = await runHook(root, "branch-check.sh");
    const message = [result.stdout.trim(), result.stderr.trim()].filter(Boolean).join("\n");
    if (message && ctx.hasUI) ctx.ui.notify(message, result.code === 0 ? "warning" : "error");
    sessionStartContext = message && process.env.AGENTIC_HANDOFF !== "1" ? message : "";
  });

  if (parentLifecycle) pi.on("before_agent_start", async (event) => {
    if (!sessionStartContext || event.messageType === "custom") return undefined;
    const content = `[agentic-scaffold session start]\n${sessionStartContext}`;
    sessionStartContext = "";
    return { message: { customType: "agentic-session-start", content, display: false } };
  });

  if (parentLifecycle) pi.on("input", async (event) => {
    if (event.source === "interactive" || event.source === "rpc") {
      stopContinuationUsed = false;
    }
  });

  pi.on("user_bash", async (event, ctx) => {
    const root = await projectRoot(ctx.cwd);
    if (isSensitiveCommand(event.command)) {
      return {
        result: {
          output: "Sensitive-file shell access denied by agentic-scaffold.",
          exitCode: 2,
          cancelled: false,
          truncated: false,
        },
      };
    }
    const result = await runHook(root, "block-destructive.sh", [], {
      cwd: root,
      tool_name: "Bash",
      tool_input: { command: event.command },
    });
    if (result.code === 0) return undefined;
    return {
      result: {
        output: result.stderr.trim() || result.stdout.trim() || "Blocked by agentic-scaffold destructive-command guard.",
        exitCode: result.code === 2 ? 2 : 1,
        cancelled: false,
        truncated: false,
      },
    };
  });

  pi.on("tool_call", async (event, ctx) => {
    const root = await projectRoot(ctx.cwd);
    const candidatePath = typeof event.input?.path === "string" ? event.input.path : "";
    if (["read", "edit", "write", "grep"].includes(event.toolName) && isSensitivePath(candidatePath, ctx.cwd)) {
      return { block: true, reason: `Sensitive path denied by agentic-scaffold: ${candidatePath}` };
    }

    if (["edit", "write"].includes(event.toolName)) {
      const guard = await runHook(root, "protect-paths.sh", [], {
        cwd: root,
        tool_name: event.toolName === "edit" ? "Edit" : "Write",
        tool_input: { file_path: candidatePath },
      });
      if (guard.code !== 0) {
        return {
          block: true,
          reason: guard.stderr.trim() || guard.stdout.trim() ||
            (guard.code === 2
              ? "Blocked by agentic-scaffold protected-path guard."
              : "agentic-scaffold protected-path guard failed closed."),
        };
      }
      return undefined;
    }

    if (event.toolName !== "bash") return undefined;
    const command = typeof event.input?.command === "string" ? event.input.command : "";
    if (isSensitiveCommand(command)) {
      return { block: true, reason: "Sensitive-file shell access denied by agentic-scaffold." };
    }

    const result = await runHook(root, "block-destructive.sh", [], {
      cwd: root,
      tool_name: "Bash",
      tool_input: { command },
    });
    if (result.code !== 0) {
      return {
        block: true,
        reason: result.stderr.trim() || result.stdout.trim() ||
          (result.code === 2
            ? "Blocked by agentic-scaffold destructive-command guard."
            : "agentic-scaffold destructive-command guard failed closed."),
      };
    }
    return undefined;
  });

  pi.on("tool_result", async (event, ctx) => {
    if (event.isError) return undefined;
    if (event.toolName === "grep") {
      const searchDir = typeof event.input?.path === "string" && event.input.path ? event.input.path : ".";
      const sshPrefix = homeSshKeyGrepPrefix(resolveToolPath(searchDir, ctx.cwd));
      const leakedPath = event.content.some(
        (item) => item.type === "text" && (SENSITIVE_GREP_RESULT.test(item.text) ||
          (sshPrefix !== null && item.text.split("\n").some((line) => foldCase(line).startsWith(foldCase(sshPrefix))))),
      );
      if (leakedPath) {
        return {
          content: textContent("Sensitive-path grep result withheld by agentic-scaffold."),
          isError: true,
        };
      }
      return undefined;
    }
    if (!["edit", "write"].includes(event.toolName)) return undefined;
    const root = await projectRoot(ctx.cwd);
    const mode = await hookMode(root);
    const payload = {
      cwd: root,
      tool_name: event.toolName === "edit" ? "Edit" : "Write",
      tool_input: { file_path: event.input?.path ?? "" },
    };

    const formatArgs = mode.strict ? ["--strict"] : [];
    const format = await runHook(root, "format-after-edit.sh", formatArgs, payload);
    const status = await runHook(root, "specs-status.sh", ["--hook"], payload);
    if (format.code !== 0) return appendHookFailure(event, "format-after-edit", format);
    if (status.code !== 0) return appendHookFailure(event, "specs-status", status);
    return undefined;
  });

  if (parentLifecycle) pi.on("agent_before_settle", async (event, ctx) => {
    if (event.outcome !== "completed") return undefined;
    const root = await projectRoot(ctx.cwd);
    const mode = await hookMode(root);
    if (mode.noStop || !(await exists(path.join(root, ".agentic", "hooks", "gate-on-stop.sh")))) {
      return undefined;
    }

    // Pi has no stop_hook_active event field. Always ask the canonical hook
    // for the current gate decision, then enforce the one-retry limit here,
    // except for an unattended-goal block: .agentic/goal.sh counts those.
    const result = await runHook(root, "gate-on-stop.sh", [], {
      stop_hook_active: false,
      session_id: sessionId,
    });
    const output = result.stdout.trim();
    let decision;
    if (!output && result.code === 0) {
      // An allowed stop may still carry a note, such as a goal that ended.
      if (result.stderr.trim() && ctx.hasUI) ctx.ui.notify(result.stderr.trim(), "warning");
      return undefined;
    }
    if (!output) {
      decision = {
        decision: "block",
        reason: result.stderr.trim() || "agentic-scaffold Stop hook failed; inspect .agentic/hooks/gate-on-stop.sh.",
      };
    } else {
      try {
        decision = JSON.parse(output);
      } catch {
        decision = {
          decision: "block",
          reason: `agentic-scaffold Stop hook returned invalid JSON: ${result.stderr.trim() || output}`,
        };
      }
    }
    if (decision?.decision !== "block" || !decision.reason) return undefined;

    const goalBlock = decision.reason.startsWith(GOAL_REASON_PREFIX);
    if (stopContinuationUsed && !goalBlock) {
      if (ctx.hasUI) ctx.ui.notify(decision.reason, "error");
      return undefined;
    }

    stopContinuationUsed = true;
    return {
      entries: [
        ...event.entries,
        {
          type: "custom_message",
          customType: "agentic-scaffold-gate",
          content: decision.reason,
          display: true,
        },
      ],
      continue: true,
    };
  });

  if (parentLifecycle) pi.on("turn_end", async (_event, ctx) => {
    if (ctx.mode !== "tui") return;
    const root = await projectRoot(ctx.cwd);
    const branch = await run("git", ["branch", "--show-current"], root, "");
    const model = ctx.model ? `${ctx.model.provider}/${ctx.model.id}` : "no model";
    const usage = ctx.getContextUsage();
    const context = usage?.percent == null ? "ctx -" : `ctx ${Math.round(usage.percent)}%`;
    ctx.ui.setStatus("agentic-scaffold", `${branch.stdout.trim() || "(no branch)"} · ${model} · ${context}`);
  });
}

export default function agenticScaffold(pi) {
  registerAgenticHooks(pi);
}
