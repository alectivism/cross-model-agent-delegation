#!/usr/bin/env bash
# Optional PreToolUse hook: block raw `codex exec` in a shell call and point to
# codex-run.sh, which picks the model, effort and sandbox. CODEX_RAW=1 in the
# command lets it through. codex-run.sh's own call to codex is not a tool call,
# so it is not affected. Needs jq; without it, or with empty input, everything passes.

HERE="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")" && pwd)"
input=$(cat)
cmd=$(printf '%s' "$input" | /usr/bin/env jq -r '.tool_input.command // empty' 2>/dev/null)
[ -n "$cmd" ] || exit 0

case "$cmd" in
  *codex-run.sh*|*CODEX_RAW=1*) exit 0 ;;
esac

if printf '%s' "$cmd" | grep -qE '(^|[;&|([:space:]])codex[[:space:]]+(exec|e)([[:space:]]|$)'; then
  cat <<JSON
{"hookSpecificOutput":{"hookEventName":"PreToolUse","permissionDecision":"deny","permissionDecisionReason":"Raw 'codex exec' is blocked. Use the wrapper: $HERE/codex-run.sh <commit|implement|explore|ingest|review|hardest|prose> [options] \"<full brief>\", then read the file it names in OUT= (see the cross-model-delegation skill). If the wrapper can't express what you need, put CODEX_RAW=1 in front of the command and say why."}}
JSON
fi
exit 0
