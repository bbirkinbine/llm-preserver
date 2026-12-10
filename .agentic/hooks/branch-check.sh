#!/usr/bin/env bash
# SessionStart hook — warns when a coding session opens on main/master, in
# a checkout that already has uncommitted changes, in a project whose
# commit guard is configured but not installed, while day-zero
# placeholders are still unfilled, or while an unattended run left decisions
# to reconcile or a goal it did not meet.
#
# Feature and fix code must be written on a dedicated branch, never on
# main. This hook is the early reminder; where the flavor installs
# pre-commit, its no-commit-to-branch hook is the hard backstop. See
# AGENTS.md -> "Git workflow".
#
# Hook output is surfaced to the agent at session start.

# symbolic-ref, not `rev-parse --abbrev-ref HEAD`: a repository with no
# commits yet has a branch but no revision, and rev-parse answers "HEAD"
# there. That is the founding session, where this warning is also the
# first evidence that the client loaded its hooks. Detached HEAD prints
# nothing and stays silent.
branch="$(git symbolic-ref --short -q HEAD 2>/dev/null || true)"

case "$branch" in
  main | master)
    echo "Git: this session started on '$branch'. Per AGENTS.md -> Git workflow,"
    echo "do not write feature or fix code on '$branch'. Create a branch first:"
    echo "  - issue-tracked work:  gh issue develop <N> --name <N>-<slug> --checkout"
    echo "  - untracked tiny work: git switch -c <type>/<slug>"
    ;;
esac

# Uncommitted changes at session start were made by someone else: another
# agent, a person, or an earlier session. Two writers in one checkout mix
# their edits into one tree and one diff (AGENTS.md -> "One writing agent per
# checkout"). A repository with no commits is the founding session, where
# everything is uncommitted by design. GIT_OPTIONAL_LOCKS=0 keeps git from
# taking the index lock another agent's git command may hold.
if git rev-parse -q --verify HEAD >/dev/null 2>&1 &&
  [[ -n "$(GIT_OPTIONAL_LOCKS=0 git status --porcelain 2>/dev/null | head -n 1)" ]]; then
  echo "Git: this checkout already has uncommitted changes. If another agent or"
  echo "person may be editing here, start this session in its own worktree"
  echo "instead (git worktree add ../<repo>-<branch> -b <branch>). If the changes"
  echo "are yours from an earlier session, continue."
fi

# The commit guard (pre-commit's no-commit-to-branch) is the mechanical stop
# for a commit on main, but it exists only after `pre-commit install`, a
# human step the bootstrap announces once. Warn every session until it is
# done. --git-path, not a literal .git/hooks path, so a linked worktree
# resolves to the shared hooks directory and core.hooksPath is honored. The
# generic flavor writes its git hook directly and ships no
# .pre-commit-config.yaml, so this stays silent there. Known limit: under a
# global core.hooksPath, another tool's hook there silences the warning, and
# `pre-commit install` itself refuses to run until that setting is unset.
# The bootstrap records the stack's install line in .agentic/scaffold-state;
# a project bootstrapped before that falls back to the README's copy, which
# the founding session fills from a placeholder.
top="$(git rev-parse --show-toplevel 2>/dev/null || true)"
if [[ -n "$top" && -f "$top/.pre-commit-config.yaml" ]]; then
  hook="$(git -C "$top" rev-parse --git-path hooks/pre-commit 2>/dev/null || true)"
  [[ -z "$hook" || "$hook" == /* ]] || hook="$top/$hook"
  if [[ -n "$hook" && ! -e "$hook" ]]; then
    install=""
    [[ ! -f "$top/.agentic/scaffold-state" ]] ||
      install="$(sed -n 's/^COMMIT_GUARD_INSTALL=//p' "$top/.agentic/scaffold-state" | head -n 1)"
    echo "Git: the commit guard is not installed (.pre-commit-config.yaml exists but"
    echo "git has no pre-commit hook), so nothing mechanical stops a commit on main."
    if [[ -n "$install" ]]; then
      echo "Tell the human, or offer to run: $install"
    else
      echo "Tell the human, or offer to run the pre-commit install line from README.md"
      echo "-> Development."
    fi
  fi
fi

# Day-zero placeholders. A {{...}} left in the contract misleads every later
# session, and nothing else notices one. The bootstrap lists the
# project-owned files it installed with markers in .agentic/placeholder-files;
# checking only those keeps out scaffold docs that mention {{ in prose, spec
# skeletons, and the project's own templates. ${{ is a GitHub Actions
# expression, not a placeholder. A listed path whose own name is a
# placeholder counts until it is renamed. Needs no git: hooks run from the
# project root, which a session may open before `git init`.
root="${top:-$PWD}"
if [[ -f "$root/.agentic/placeholder-files" ]]; then
  unfilled=""
  while IFS= read -r rel; do
    [[ -n "$rel" && -e "$root/$rel" ]] || continue
    if [[ "$rel" == *"{{"* ]]; then
      unfilled="${unfilled:+$unfilled, }$rel (name)"
    elif [[ -f "$root/$rel" ]]; then
      count="$(grep -oE '(^|[^$])[{][{]' "$root/$rel" 2>/dev/null | wc -l | tr -d ' ')"
      [[ "$count" == 0 ]] || unfilled="${unfilled:+$unfilled, }$rel ($count)"
    fi
  done <"$root/.agentic/placeholder-files"
  if [[ -n "$unfilled" ]]; then
    echo "Setup: day-zero placeholders are still unfilled: $unfilled."
    echo "Before other work, tell the human and offer to finish them: fill what the"
    echo "conversation or docs/specs/0000-product.md (where it exists) already settles,"
    echo "ask one question at a time for the rest, and write \"not decided yet\" where"
    echo "that is the truth."
    if [[ ! -f "$root/docs/specs/0000-product.md" ]] &&
      [[ -f "$root/.claude/commands/product-spec.md" ||
        -f "$root/.agents/skills/product-spec/SKILL.md" ||
        -f "$root/.pi/prompts/product-spec.md" ]]; then
      echo "There is no product spec yet: offer the product-spec interview first;"
      echo "its answers fill most of these."
    fi
  fi
fi

# Unattended runs. /unattended logs each decision it makes for the human under
# a spec's `## Unattended decisions`; reconcile marks each entry `— kept` or
# `— overridden`. An unmarked entry is a decision nobody has reviewed, and the
# human may be in a new session days later, so name it every session. A goal
# (.agentic/goal.sh, state in .agentic/goal/state) that is still active or
# stopped without being met is the other thing to report.
# Both read only; this hook also fires on compaction and resume, so it never
# changes the goal state.
if [[ -d "$root/docs/specs" ]]; then
  for spec in "$root"/docs/specs/*.md; do
    # README.md documents the section format in a fenced example.
    [[ -f "$spec" && "$(basename "$spec")" != README.md ]] || continue
    count="$(awk '
      function close_entry() { if (open && !marked) n++; open = 0; marked = 0 }
      /^(```|~~~)/ { fenced = !fenced; next }
      fenced { next }
      /^## / { close_entry(); in_section = ($0 == "## Unattended decisions"); next }
      !in_section { next }
      /^- / { close_entry(); open = 1 }
      open && /(—|--) *(kept|overridden)/ { marked = 1 }
      END { close_entry(); print n + 0 }
    ' "$spec")"
    if [[ "$count" != 0 ]]; then
      echo "Unattended: $(basename "$spec") has $count unreconciled decision(s) an"
      echo "unattended run made for the human. Before other work, tell the human and"
      echo "offer the unattended reconcile step (keep or override each one)."
    fi
  done
fi
goal_state="$root/.agentic/goal/state"
if [[ -f "$goal_state" ]]; then
  goal_line="$(grep -m1 '^STATE=' "$goal_state" | cut -d= -f2-)"
  goal_spec="$(grep -m1 '^SPEC=' "$goal_state" | cut -d= -f2-)"
  case "$goal_line" in
    met) ;;
    active)
      echo "Unattended: a goal is active for $goal_spec. If no unattended run is still"
      echo "going, it ended before meeting the goal. Tell the human, show"
      echo "\`bash .agentic/goal.sh status\`, and let them resume it or clear it."
      ;;
    *)
      echo "Unattended: the goal for $goal_spec ended without being met ($goal_line)."
      echo "Tell the human, show \`bash .agentic/goal.sh status\`, and let them decide"
      echo "what to do; \`bash .agentic/goal.sh clear\` removes it."
      ;;
  esac
fi
