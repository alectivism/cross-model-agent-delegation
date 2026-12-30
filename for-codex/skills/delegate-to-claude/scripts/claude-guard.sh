#!/usr/bin/env bash
# Optional hook: block raw `claude -p` in a shell call and point to claude-run.sh,
# which picks the model, effort, permission mode and tools. CLAUDE_RAW=1 in the
# command lets it through. claude-run.sh's own call to claude is not a tool call,
# so it is not affected.
#
# Reads the tool call as JSON on stdin and prints a deny decision when it matches.
# Needs jq; without it, or with empty input, it lets everything through.

HERE="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")" && pwd)"
input=$(cat)
cmd=$(printf '%s' "$input" | /usr/bin/env jq -r '.tool_input.command // empty' 2>/dev/null)
[ -n "$cmd" ] || exit 0

case "$cmd" in
  *claude-run.sh*|*CLAUDE_RAW=1*) exit 0 ;;
esac

# `claude -p` or `claude --print`, also through a `claude-<name>` launcher, but not `claude mcp`, `claude plugin` and so on.
if printf '%s' "$cmd" | grep -qE '(^|[;&|([:space:]/])claude(-[A-Za-z0-9_-]+)?[[:space:]]+([^;&|]*[[:space:]])?(-p|--print)([[:space:]]|$)'; then
  cat <<JSON
{"hookSpecificOutput":{"hookEventName":"PreToolUse","permissionDecision":"deny","permissionDecisionReason":"Raw 'claude -p' is blocked. Use the wrapper: $HERE/claude-run.sh <commit|implement|explore|ingest|review|hardest> [options] \"<full-context prompt>\", then read the file it names in OUT= (see the delegate-to-claude skill). A raw call loads every MCP server and skill, and an alias such as haiku can change model without telling you. If the wrapper can't express what you need, put CLAUDE_RAW=1 in front of the command and say why."}}
JSON
fi
exit 0
