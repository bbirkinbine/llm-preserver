#!/usr/bin/env bash
# Shared PostToolUse hook — format after edits, with optional strict checks.
#
# Formats only the files the edit touched, read from the hook payload on
# stdin: `tool_input.file_path` (Claude Code, Pi) or the `*** Add File:` /
# `*** Update File:` / `*** Move to:` lines of a Codex apply_patch. Formatting
# the whole tree here would rewrite files the edit never named, which breaks
# the test-first scope audit, a handoff's plan scope, and the human's
# uncommitted work. The gate's format-check still covers the whole tree.
#
# Every toolchain failure exits 2 with a one-line header and the tool output
# on stderr. Claude Code and Codex show a PostToolUse hook's stderr to the
# model only on exit 2; Claude reports any other non-zero exit to the human
# alone, and Codex does not document it. Pi's adapter relays any non-zero
# exit. Codex replaces the tool result with that stderr, so the header says
# the edit was applied; without it the agent may re-apply a patch that landed.

set -euo pipefail

# Run from the project root (two levels above .agentic/hooks/) so the
# readiness guard and formatting target the project no matter what CWD the
# invoking client used. If the project root cannot be resolved there is no
# toolchain to run and nothing to report, so exit quietly.
# The tools are named only in .agentic/toolchain.sh.
cd "$(dirname "${BASH_SOURCE[0]}")/../.." || exit 0
root="$(pwd -P)"

payload=""
[[ -t 0 ]] || payload="$(cat)"

TOOLCHAIN=.agentic/toolchain.sh

# report_failure prints the header and the failing step's output to stderr,
# then exits 2.
report_failure() {
  printf 'format-after-edit: the edit was applied, but %s. Fix what is reported below; do not re-apply the edit.\n' "$1" >&2
  [[ -z "$2" ]] || printf '%s\n' "$2" >&2
  exit 2
}

# feedback runs one toolchain step and reports its output only if it fails.
feedback() {
  local step="$1" output
  shift
  output="$("$@" 2>&1)" || report_failure "the $step step failed" "$output"
}

syntax="$(bash -n "$TOOLCHAIN" 2>&1)" \
  || report_failure "$TOOLCHAIN is missing or has a syntax error" "$syntax"
status=0
ready="$(bash "$TOOLCHAIN" ready 2>&1)" || status=$?
[[ "$status" == 3 ]] && exit 0
[[ "$status" == 0 ]] || report_failure "the toolchain is not ready (status $status)" "$ready"

# Relative paths resolve against the client's working directory.
cwd="$(printf '%s' "$payload" \
  | sed -n 's/.*"cwd"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p' | head -1)"
[[ -n "$cwd" ]] || cwd="$root"

paths=()
while IFS= read -r path; do
  [[ -n "$path" ]] || continue
  [[ "$path" == /* ]] || path="$cwd/$path"
  # Deleted files and paths outside the project are not ours to format.
  [[ -f "$path" ]] || continue
  dir="$(cd "$(dirname "$path")" && pwd -P)" || continue
  path="$dir/$(basename "$path")"
  [[ "$path" == "$root"/* ]] || continue
  paths+=("$path")
done < <(
  printf '%s\n' "$payload" \
    | sed -n 's/.*"file_path"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p'
  # apply_patch arrives as one JSON string, so its newlines are literal \n.
  printf '%s\n' "$payload" | awk '{ gsub(/\\n/, "\n"); print }' \
    | sed -En 's/^\*\*\* (Add File|Update File|Move to): (.*)$/\2/p'
)

if ((${#paths[@]})); then
  feedback format bash "$TOOLCHAIN" format "${paths[@]}"
fi

if [[ "${1:-}" == "--strict" ]]; then
  feedback lint bash "$TOOLCHAIN" lint
  feedback typecheck bash "$TOOLCHAIN" typecheck
fi
