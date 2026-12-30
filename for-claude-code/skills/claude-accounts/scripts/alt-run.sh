#!/usr/bin/env bash
# alt-run.sh — run one headless Claude Code task on your second login and hand
# the answer back to the calling session. Same contract as codex-run.sh.
#
# The child has the same skills, CLAUDE.md, hooks and MCP servers as your main
# login (claude.ai connectors come from the second account's own settings). It
# sees none of the caller's conversation, so the prompt must carry full context.
#
# Usage:
#   alt-run.sh [options] "<full-context prompt>"
# Options:
#   --name <n>         which second login (default: $CLAUDE_ALT_NAME or personal)
#   --model <m>        model alias or id (default: your settings)
#   --effort <e>       low|medium|high|xhigh|max (default: your settings)
#   --mode <m>         permission mode: default|plan|acceptEdits|auto|dontAsk (default: your settings)
#   --budget <usd|none>
#                      stop once the run has cost this much at API prices, checked between
#                      turns. A subscription is not billed for it: it is a measure of size, and
#                      a runaway run ends. Default: $CLAUDE_RUN_BUDGET_USD, else 20.
#   --mcp all|none     MCP servers and claude.ai connectors. Default: all, but none when the
#                      working folder is a temp folder, where a one-off question rarely needs
#                      them and every tool definition costs tokens on every turn.
#   --add-dir <dir>    another folder the run may use (repeatable)
#   --resume <id>      continue an earlier session, from this script or any login
#   --allow-account-switch
#                      let --resume continue a session another account started. Claude Code refuses
#                      without it, because the whole conversation is then sent under this login.
#   -C <dir>           working directory (default: current)
#   -o <file>          output file (default: mktemp)
#
# Stdout ends with: ACCOUNTS ... (when accounts.py has readings), SESSION=<id>, OUT=<file>. Read OUT.
# Exit status: 0 on success, 1 when the run failed (reason in OUT), 2 on bad usage.
# Raw JSON result (cost, turns, errors) at <OUT>.json, child stderr at <OUT>.err.
set -euo pipefail
umask 077
case "${1:-}" in -h|--help) sed -n '2,/^set /{/^set /d;s/^# \{0,1\}//;p;}' "${BASH_SOURCE[0]}"; exit 0 ;; esac

HERE="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")" && pwd)"
die() { echo "alt-run: $*" >&2; exit 2; }
USAGE='usage: alt-run.sh [--name N] [--model M] [--effort E] [--mode M] [--budget USD|none] [--mcp all|none] [--add-dir dir]... [--resume ID] [--allow-account-switch] [-C dir] [-o file] "<prompt>"'

NAME="${CLAUDE_ALT_NAME:-personal}" MODEL="" EFFORT="" MODE="" RESUME="" DIR="" OUT="" MCP="" BUDGET="${CLAUDE_RUN_BUDGET_USD:-20}"
ADD_DIRS=() SWITCH=0
while [ $# -gt 1 ]; do
  case "$1" in
    --) shift; break ;;
    --allow-account-switch) SWITCH=1; shift; continue ;;
  esac
  [ $# -ge 3 ] || die "$USAGE"  # every option takes a value, and the prompt still has to follow
  case "$1" in
    --name)    NAME="$2" ;;
    --model)   MODEL="$2" ;;
    --effort)  case "$2" in low|medium|high|xhigh|max) EFFORT="$2" ;; *) die "invalid --effort: $2" ;; esac ;;
    --mode)    case "$2" in default|plan|acceptEdits|auto|dontAsk) MODE="$2" ;; *) die "invalid --mode: $2 (default, plan, acceptEdits, auto or dontAsk)" ;; esac ;;
    --budget)  BUDGET="$2" ;;
    --mcp)     case "$2" in all|none) MCP="$2" ;; *) die "invalid --mcp: $2 (all or none)" ;; esac ;;
    --add-dir) [ -d "$2" ] || die "no such folder: $2"; ADD_DIRS+=(--add-dir "$(cd "$2" && pwd)") ;;
    --resume)  RESUME="$2" ;;
    -C)        DIR="$2" ;;
    -o)        OUT="$2" ;;
    *)         die "unknown option: $1" ;;
  esac
  shift 2
done
[ $# -eq 1 ] && [ -n "$1" ] || die "$USAGE"
PROMPT="$1"
[ "$BUDGET" = none ] || [[ "$BUDGET" =~ ^[0-9]+(\.[0-9]+)?$ ]] || die "invalid --budget: $BUDGET (dollars, or none)"
[[ "$NAME" =~ ^[A-Za-z0-9_-]+$ ]] || die "invalid --name: $NAME"
LAUNCHER="$HOME/.local/bin/claude-$NAME"
[ -x "$LAUNCHER" ] || die "$LAUNCHER not found; run $HERE/setup.sh $NAME, then claude-$NAME auth login"

[ -n "$OUT" ] || OUT="$(mktemp "${TMPDIR:-/tmp}/alt-run.XXXXXX")"
[[ "$OUT" = /* ]] || OUT="$PWD/$OUT"
META="$OUT.json"; ERR="$OUT.err"; SID=""
[ -z "$DIR" ] || cd "$DIR" || die "cannot open the folder $DIR"
if [ -z "$MCP" ]; then
  MCP=all
  TEMP="$(cd "${TMPDIR:-/tmp}" 2>/dev/null && pwd -P || echo /tmp)"
  case "$(pwd -P)/" in /tmp/*|/private/tmp/*|"$TEMP"/*) MCP=none ;; esac
fi
trap 'echo "SESSION=$SID"; echo "OUT=$OUT"' EXIT

ARGS=(-p --output-format json)
[ -z "$MODEL" ]  || ARGS+=(--model "$MODEL")
[ -z "$EFFORT" ] || ARGS+=(--effort "$EFFORT")
[ -z "$MODE" ]   || ARGS+=(--permission-mode "$MODE")
[ -z "$RESUME" ] || ARGS+=(--resume "$RESUME")
[ "$SWITCH" = 0 ] || ARGS+=(--allow-account-switch)
[ "$BUDGET" = none ] || ARGS+=(--max-budget-usd "$BUDGET")
[ "$MCP" = all ] || ARGS+=(--strict-mcp-config)  # with no --mcp-config beside it, this drops every server
ARGS+=(${ADD_DIRS[@]+"${ADD_DIRS[@]}"})

echo "alt-run: login=$NAME model=${MODEL:-default} effort=${EFFORT:-default} mode=${MODE:-default} budget=$BUDGET mcp=$MCP resume=${RESUME:-no} cwd=$PWD" >&2

# Drop the calling session's identity, so the child is its own top-level session, and its
# cmux pane, so the child can't type into the pane it was started from.
for v in $(compgen -e); do
  case "$v" in
    CLAUDE_CODE_MESSAGING_*|CLAUDE_CODE_SESSION_*|CLAUDE_CODE_CHILD_*|CLAUDE_CODE_BRIDGE_*|CLAUDE_CODE_ENTRYPOINT|CLAUDE_CODE_EXECPATH|CLAUDECODE|CLAUDE_PID|CLAUDE_EFFORT) unset "$v" 2>/dev/null || : ;;
    CMUX_SURFACE_ID|CMUX_PANEL_ID|CMUX_TAB_ID|CMUX_WORKSPACE_ID|CMUX_CLAUDE_PID|CMUX_AGENT_LAUNCH_*) unset "$v" 2>/dev/null || : ;;
  esac
done
# `--` because --add-dir takes any number of folders and would swallow the prompt.
"$LAUNCHER" "${ARGS[@]}" -- "$PROMPT" </dev/null >"$META" 2>"$ERR" && RC=0 || RC=$?

if SID="$(python3 -I - "$META" "$OUT" "$NAME" <<'PY'
import json, sys
meta, out, name = sys.argv[1:4]
with open(meta, encoding="utf-8", errors="replace") as f:
    raw = f.read()
try:
    d = json.loads(raw)
    if not isinstance(d, dict):
        raise ValueError
except ValueError:
    with open(out, "w", encoding="utf-8") as f:
        f.write(f"alt-run FAILED: no JSON result; see {out}.err. Signed in? claude-{name} auth status\n{raw[:2000]}")
    sys.exit(1)
sid, cost, turns = d.get("session_id") or "", d.get("total_cost_usd"), d.get("num_turns")
price = f"${cost:.2f} at API prices" if isinstance(cost, (int, float)) else "cost unknown"
text = d.get("result")
if d.get("subtype") == "error_max_budget_usd":
    text = (f"alt-run STOPPED at its budget: {price}, turns: {turns}. The work so far is in the session and in any files it changed. "
            f"Look at that first. To go on: --resume {sid} --budget <a higher number>")
elif not text:
    text = f"alt-run FAILED: {d.get('subtype')} {d.get('errors') or ''}"
with open(out, "w", encoding="utf-8") as f:
    f.write(text)
print(f"alt-run: is_error={d.get('is_error')} turns={turns} duration_s={round((d.get('duration_ms') or 0) / 1000)} cost={price}", file=sys.stderr)
print(sid, end="")
sys.exit(1 if d.get("is_error") or not d.get("result") else 0)
PY
)"; then STATUS=0; else STATUS=1; fi
[ "$RC" -eq 0 ] || STATUS=1
[ -s "$ERR" ] && { echo "alt-run: child stderr (first lines):" >&2; head -5 "$ERR" >&2; }

CLAUDE_ALT_NAME="$NAME" python3 "$HERE/accounts.py" line 2>/dev/null | grep -E '%' || true
exit $STATUS
