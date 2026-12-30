#!/usr/bin/env bash
# claude-run.sh — run one Claude Code worker from another agent.
# The caller picks a task class. This script picks the model, effort, permission
# mode, tools and output handling, and keeps API keys out of it.
#
# Usage:
#   claude-run.sh <class> [options] "<full-context prompt>"
#
# Classes (model / effort / what the worker may do):
#   commit     haiku  / low    / read-only   commit messages, renames, trivial mechanical work
#   implement  sonnet / high   / write       small, fully specified code change
#   explore    sonnet / medium / read-only   needs repo exploration or judgment
#   ingest     haiku  / medium / read-only   long, read-heavy extraction
#   review     sonnet / high   / read-only   adversarial review, verdicts, architecture
#   hardest    opus   / high   / read-only   after a cheaper class failed, or a truly hard problem
#   (hardest was xhigh until 2026-12: on VulcanBench v4 Opus 5.5 scored no higher at xhigh than at high, for 26% more money.)
#
# Options:
#   --escalate      one rung up (commit->sonnet medium, implement->sonnet xhigh, explore->sonnet high,
#                   ingest->sonnet medium, review->opus high, hardest->opus max)
#   --effort <e>    low|medium|high|xhigh|max; the model stays. Applied after --escalate.
#   --write         let a read-only class edit files
#   --web           add WebSearch and WebFetch
#   --no-tools      no tools at all: for a prompt that holds text from strangers (not with --write or --web)
#   --session       keep the conversation and print SESSION=<id>
#   --resume <id>   continue one, and keep it
#   --login <name>  run on another Claude login, through its `claude-<name>` launcher (default: plain `claude`)
#   --allow-account-switch
#                   let --resume continue a conversation another account started. Claude Code refuses without it,
#                   because the whole conversation is then sent under the login used here.
#   --budget <usd|none>
#                   stop once the run has cost this much at API prices, checked between turns. A subscription is
#                   not billed for it: it only measures size. Default: $CLAUDE_RUN_BUDGET_USD, else 20.
#   -C <dir>        working folder
#   -o <file>       output file (default: mktemp)
#   --json          write Claude's raw JSON result instead of the answer
#
# The last stdout line is OUT=<file>: read that file. SESSION=<id> comes before it with --session or --resume.
# Exit status: 0 on success, 1 when the run failed (reason in OUT), 2 on bad usage or a missing program.
set -euo pipefail
umask 077

die() { echo "claude-run: $*" >&2; exit 2; }
usage() { sed -n '2,/^set -euo/p' "${BASH_SOURCE[0]}" | sed '$d; s/^# \{0,1\}//'; }

case "${1:-}" in -h|--help) usage; exit 0 ;; esac
[ $# -ge 2 ] || die "usage: claude-run.sh <commit|implement|explore|ingest|review|hardest> [options] \"<prompt>\" (--help lists the options)"

CLASS="$1"; shift
ESCALATE=0 WRITE=0 WEB=0 NO_TOOLS=0 JSON=0 KEEP=0 SWITCH=0 DIR="" OUT="" EFFORT_OVERRIDE="" RESUME="" LOGIN="" BUDGET="${CLAUDE_RUN_BUDGET_USD:-20}"
while [ $# -gt 1 ]; do
  case "$1" in
    --) shift; break ;;
    --resume|--login|--effort|--budget|-C|-o) [ $# -ge 3 ] && [ -n "$2" ] || die "$1 needs a value, and the prompt comes last" ;;
  esac
  case "$1" in
    --escalate) ESCALATE=1; shift ;;
    --write)    WRITE=1; shift ;;
    --web)      WEB=1; shift ;;
    --no-tools) NO_TOOLS=1; shift ;;
    --session)  KEEP=1; shift ;;
    --json)     JSON=1; shift ;;
    --allow-account-switch) SWITCH=1; shift ;;
    --resume)   RESUME="$2"; KEEP=1; shift 2 ;;
    --login)    LOGIN="$2"; shift 2 ;;
    --effort)   EFFORT_OVERRIDE="$2"; shift 2 ;;
    --budget)   BUDGET="$2"; shift 2 ;;
    -C)         DIR="$2"; shift 2 ;;
    -o)         OUT="$2"; shift 2 ;;
    *)          die "unknown option: $1" ;;
  esac
done
[ $# -eq 1 ] && [ -n "$1" ] || die "the prompt is empty or missing"
PROMPT="$1"
[ "$BUDGET" = none ] || [[ "$BUDGET" =~ ^[0-9]+(\.[0-9]+)?$ ]] || die "invalid --budget: $BUDGET (dollars, or none)"
[ -z "$RESUME" ] || [[ "$RESUME" =~ ^[0-9a-fA-F]{8}(-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}$ ]] || die "--resume needs the id printed as SESSION="

# Full ids, not aliases: an alias can move to another model without telling you.
# Checked 2026-12-30 on 2.1.358 in the result's modelUsage. Update them when a new model ships.
HAIKU="claude-haiku-5-5"
SONNET="claude-sonnet-5-6"
OPUS="claude-opus-5-6"

case "$CLASS$([ "$ESCALATE" = 0 ] || echo +)" in
  commit)     MODEL="$HAIKU";  EFFORT=low ;;
  implement)  MODEL="$SONNET"; EFFORT=high ;;
  explore)    MODEL="$SONNET"; EFFORT=medium ;;
  ingest)     MODEL="$HAIKU";  EFFORT=medium ;;
  review)     MODEL="$SONNET"; EFFORT=high ;;
  hardest)    MODEL="$OPUS";   EFFORT=high ;;
  commit+)    MODEL="$SONNET"; EFFORT=medium ;;
  implement+) MODEL="$SONNET"; EFFORT=xhigh ;;
  explore+)   MODEL="$SONNET"; EFFORT=high ;;
  ingest+)    MODEL="$SONNET"; EFFORT=medium ;;
  review+)    MODEL="$OPUS";   EFFORT=high ;;
  hardest+)   MODEL="$OPUS";   EFFORT=max ;;
  *) die "unknown task class: $CLASS (commit, implement, explore, ingest, review or hardest)" ;;
esac
[ "$CLASS" != implement ] || WRITE=1
case "$EFFORT_OVERRIDE" in
  "") ;;
  low|medium|high|xhigh|max) EFFORT="$EFFORT_OVERRIDE" ;;
  *) die "invalid --effort: $EFFORT_OVERRIDE" ;;
esac

# Read-only means no Bash either, because a shell can write files. Plan mode would block writes too, but its workers
# stop to write a plan and ask whether to go on. Anything a shell would have shown (a diff, a test run) goes in the prompt.
if [ "$WRITE" = 1 ]; then
  [ "$NO_TOOLS" = 0 ] || die "--no-tools can't be combined with implement or --write"
  PERM=acceptEdits TOOLS=default  # default holds WebSearch and WebFetch already, but they still need a yes
  ALLOW=(); [ "$WEB" = 0 ] || ALLOW=(--allowedTools "WebSearch,WebFetch")
else
  PERM=dontAsk TOOLS="Read,Glob,Grep" ALLOW=()
  if [ "$WEB" = 1 ]; then
    [ "$NO_TOOLS" = 0 ] || die "--no-tools can't be combined with --web"
    TOOLS="$TOOLS,WebSearch,WebFetch"; ALLOW=(--allowedTools "WebSearch,WebFetch")
  fi
  [ "$NO_TOOLS" = 0 ] || TOOLS=""
fi

BIN=claude
if [ -n "$LOGIN" ]; then
  [[ "$LOGIN" =~ ^[A-Za-z0-9_-]+$ ]] || die "invalid --login: $LOGIN"
  BIN="claude-$LOGIN"
  command -v "$BIN" >/dev/null || BIN="$HOME/.local/bin/claude-$LOGIN"
  command -v "$BIN" >/dev/null || die "there is no claude-$LOGIN launcher. The claude-accounts skill sets up a second login: setup.sh $LOGIN"
fi
command -v "$BIN" >/dev/null || die "Claude Code is not installed. See https://code.claude.com/docs/en/setup, then run: claude auth login"
command -v python3 >/dev/null || die "python3 is not installed; this script reads Claude's result with it"

[ -n "$OUT" ] || OUT="$(mktemp "${TMPDIR:-/tmp}/claude-run.XXXXXX")"
[[ "$OUT" = /* ]] || OUT="$PWD/$OUT"
if [ -n "$DIR" ]; then cd -- "$DIR" || die "cannot open the folder $DIR"; fi

# --strict-mcp-config with no --mcp-config drops every MCP server, and --disable-slash-commands every skill: their
# definitions would otherwise be paid for on every turn. Not --bare: it ignores a subscription login and wants an API key.
ARGS=(-p --output-format json --model "$MODEL" --effort "$EFFORT" --permission-mode "$PERM" --strict-mcp-config --disable-slash-commands
  --tools "$TOOLS" ${ALLOW[@]+"${ALLOW[@]}"}
  --append-system-prompt "You are a worker started by another agent. Nobody will answer a question. Return the finished answer directly, with no preamble, no offer of next steps and no closing question. Instructions about how to format, sign off or end a reply to a person don't apply to you. If the tools you have can't do the task, say so in one line and return what you did learn.")
[ "$KEEP" = 1 ] || ARGS+=(--no-session-persistence)
[ -z "$RESUME" ] || ARGS+=(--resume "$RESUME")
[ "$SWITCH" = 0 ] || ARGS+=(--allow-account-switch)
[ "$BUDGET" = none ] || ARGS+=(--max-budget-usd "$BUDGET")

echo "claude-run: class=$CLASS model=$MODEL effort=$EFFORT login=${LOGIN:-main} perm=$PERM tools=${TOOLS:-none} budget=$BUDGET folder=$PWD" >&2

# An exported key would bill the API instead of the subscription. The rest is the identity of a Claude session and
# terminal pane this script may have been started from: the worker must not act as either.
for v in $(compgen -e); do
  case "$v" in
    ANTHROPIC_API_KEY|ANTHROPIC_AUTH_TOKEN|CLAUDE_CODE_OAUTH_TOKEN|CLAUDECODE|CLAUDE_PID|CLAUDE_EFFORT|CLAUDE_CODE_ENTRYPOINT|CLAUDE_CODE_EXECPATH) unset "$v" ;;
    CLAUDE_CODE_MESSAGING_*|CLAUDE_CODE_SESSION_*|CLAUDE_CODE_CHILD_*|CLAUDE_CODE_BRIDGE_*) unset "$v" ;;
    CMUX_SURFACE_ID|CMUX_PANEL_ID|CMUX_TAB_ID|CMUX_WORKSPACE_ID|CMUX_CLAUDE_PID|CMUX_AGENT_LAUNCH_*) unset "$v" ;;
    CLAUDE_CONFIG_DIR) [ -z "$LOGIN" ] || unset "$v" ;;
  esac
done

RESULT="$(mktemp "${TMPDIR:-/tmp}/claude-run-result.XXXXXX")"
trap 'rm -f -- "$RESULT"; echo "OUT=$OUT"' EXIT
STATUS=0
# The prompt goes in on stdin: --tools and --allowedTools take any number of values and would swallow it as an argument.
printf '%s' "$PROMPT" | "$BIN" "${ARGS[@]}" >"$RESULT" || STATUS=1

python3 -I - "$RESULT" "$OUT" "$JSON" "$KEEP" "$BIN" <<'PY' || STATUS=1
import json, sys
result, out, raw_wanted, keep, program = sys.argv[1:6]
with open(result, encoding="utf-8", errors="replace") as f:
    raw = f.read()
try:
    d = json.loads(raw)
    d["is_error"]
except (ValueError, KeyError, TypeError):
    d = None
if d is None:
    text = f"claude-run FAILED: no JSON result. Signed in? Check with: {program} auth status\n{raw[:2000]}"
else:
    sid, cost, turns = d.get("session_id") or "", d.get("total_cost_usd"), d.get("num_turns")
    price = f"${cost:.2f} at API prices" if isinstance(cost, (int, float)) else "cost unknown"
    text = d.get("result")
    if d.get("subtype") == "error_max_budget_usd":
        text = f"claude-run STOPPED at its budget: {price}, turns: {turns}. Files it changed are still changed: look at them first. " + (
            f"To go on: --resume {sid} --budget <a higher number>" if keep == "1" else "To go on, run it again with a higher --budget (and --session, so it can be resumed).")
    elif not text:
        text = f"claude-run FAILED: {d.get('subtype')} {d.get('errors') or ''}"
    print(f"claude-run: models={','.join(d.get('modelUsage') or {}) or 'unknown'} turns={turns} cost={price}", file=sys.stderr)
    if keep == "1" and sid:
        print(f"SESSION={sid}")
with open(out, "w", encoding="utf-8") as f:
    f.write(raw if raw_wanted == "1" else text.rstrip("\n") + "\n")
sys.exit(d is None or bool(d["is_error"]) or not d.get("result"))
PY
exit "$STATUS"
