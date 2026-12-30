#!/usr/bin/env bash
# grok-run.sh — run one headless Grok Build CLI (`grok`) task on a SuperGrok
# subscription (grok.com login kept by grok in ~/.grok, never an API key) and hand
# the answer back.
#
# Usage: grok-run.sh [options] <class> "<full-context prompt>"
# Classes (model ids from `grok models`, verified 2026-12-30 on grok 2.0.31):
#   review    newest grok, medium   fourth-family second opinion or approval on a draft, plan, argument or code
#   prose     newest grok, medium   critique of reader-facing prose; candidate wording as reference only
#   research  newest grok, medium   live web + X (Twitter) search, recency checks, "what are people saying"
#   task      newest grok, medium   multi-step read-only investigation of the files under -C
#   fast      newest grok, low      extraction, classification, mechanical reads
# "Newest grok" = grok-models.py resolve: the highest plain grok-X.Y in `grok models`
# (grok-4.7 on 2026-12-30), cached 24h. GROK_MODEL=<slug> or --model overrides.
# grok-<version>-build-fast is faster but costs twice the usage; pass it with --model only when speed matters.
# Options:
#   --model <id>      override the class model (any id from `grok models`)
#   --effort <level>  low | medium | high | xhigh (override the class effort)
#   --web             allow web + X search in a class that has it off (all but research)
#                     Search depends on your grok version, plan and settings. A run that had no
#                     search tool says so in OUT and exits 1; see references/grok.md.
#   --session         print SESSION=<id> for later follow-ups
#   --resume <id>     send a follow-up in that session and print SESSION again
#   -C <dir>          folder Grok may read (absolute paths); it never becomes the working dir
#   -o <file>         output file (default: mktemp)
#   --timeout <sec>   kill the run after this long (default 1800 when timeout or gtimeout is available)
#   --max-turns <n>   cap on agent turns (default 40)
#
# Every run is read-only by construction:
#   - built-in tools limited to read_file, grep, list_dir (+ web search and fetch for
#     research and --web);
#     no shell, no file edits, no subagents; MCP meta-tools removed (--tools alone
#     keeps search_tool/use_tool: seen 2026-12-04) and MCPTool(*) denied
#   - --sandbox read-only (macOS Seatbelt): writes only to ~/.grok and temp dirs
#   - working dir is a fresh untrusted temp dir, so Grok's imported Claude hooks,
#     project rules and project MCP config do not load; Claude compat scanning is off
#   - every exported *_KEY / *_TOKEN variable (XAI_API_KEY included) is unset, so a
#     lapsed login fails loudly instead of billing an API key
# Grok sees nothing of the calling conversation. The prompt carries everything.
# Stdout: SESSION=<id> (with --session or --resume), then OUT=<file> last. Read OUT.
# Exit status: 0 on success, 1 when the run failed (reason in OUT), 2 on bad usage.
set -uo pipefail
umask 077
case "${1:-}" in -h|--help) sed -n '2,/^set /{/^set /d;s/^# \{0,1\}//;p;}' "${BASH_SOURCE[0]}"; exit 0 ;; esac
die() { echo "grok-run: $*" >&2; exit 2; }

MODEL="" EFFORT="" DIR="" OUT="" SESSION=0 RESUME="" WEB=0 TIMEOUT=1800 MAX_TURNS=40
TIMEOUT_EXPLICIT=0
while [ $# -gt 2 ]; do
  case "$1" in
    --model) MODEL="$2"; shift 2 ;;
    --effort) EFFORT="$2"; shift 2 ;;
    --web) WEB=1; shift ;;
    --session) SESSION=1; shift ;;
    --resume)
      [[ "$2" =~ ^[[:xdigit:]]{8}-[[:xdigit:]]{4}-[[:xdigit:]]{4}-[[:xdigit:]]{4}-[[:xdigit:]]{12}$ ]] || die "--resume requires a UUID"
      SESSION=1 RESUME="$2"; shift 2 ;;
    -C) DIR="$2"; shift 2 ;;
    -o) OUT="$2"; shift 2 ;;
    --timeout) TIMEOUT="$2" TIMEOUT_EXPLICIT=1; shift 2 ;;
    --max-turns) MAX_TURNS="$2"; shift 2 ;;
    *) die "unknown option $1" ;;
  esac
done
[ $# -eq 2 ] || die "usage: grok-run.sh [--session | --resume id] [--model id] [--effort e] [--web] [-C dir] [-o file] <review|prose|research|task|fast> \"<prompt>\""
[[ "$TIMEOUT" =~ ^0*[1-9][0-9]*$ ]] || die "--timeout must be a positive integer"
[[ "$MAX_TURNS" =~ ^0*[1-9][0-9]*$ ]] || die "--max-turns must be a positive integer"

# macOS ships no `timeout`; use coreutils' timeout or gtimeout when present.
TO=()
if command -v timeout >/dev/null; then TO=(timeout "$TIMEOUT")
elif command -v gtimeout >/dev/null; then TO=(gtimeout "$TIMEOUT")
elif [ "$TIMEOUT_EXPLICIT" = 1 ]; then die "--timeout requires timeout or gtimeout"
else TIMEOUT=""
fi

CLASS="$1" PROMPT="$2"
TOOLS="read_file,grep,list_dir"
case "$CLASS" in
  review)   DEF_EFFORT=medium ;;
  prose)    DEF_EFFORT=medium ;;
  research) DEF_EFFORT=medium WEB=1 ;;
  task)     DEF_EFFORT=medium ;;
  fast)     DEF_EFFORT=low ;;
  *) die "unknown class $CLASS" ;;
esac
EFFORT="${EFFORT:-$DEF_EFFORT}"
case "$EFFORT" in low|medium|high|xhigh) ;; *) die "effort must be low, medium, high or xhigh" ;; esac
GROK="${GROK_PATH:-$HOME/.grok/bin/grok}"
[[ "$GROK" = /* ]] || GROK="$PWD/$GROK"
[ -x "$GROK" ] || GROK="$(command -v grok)" || die "grok is not installed: see https://docs.x.ai/build/overview , then run grok login"
[[ "$GROK" = /* ]] || GROK="$PWD/$GROK"
[ -e "$HOME/.grok/auth.json" ] || die "not signed in to grok.com: run \`grok login\` once in a terminal"
# grok 2.x counts search as an ordinary tool, so it has to be named. 1.x turned it on by
# itself, and a name it doesn't know can loosen its whole tool list, so 1.x never gets them.
if [ "$WEB" = 1 ]; then
  [ "$CLASS" = research ] && TOOLS="$TOOLS,web_fetch"
  case "$("$GROK" --version 2>/dev/null </dev/null)" in
    "grok 1."*|"") ;;
    *) TOOLS="$TOOLS,web_search,XSearch" ;;
  esac
fi
if [ -n "$DIR" ]; then
  [ -d "$DIR" ] || die "no such dir $DIR"
  DIR="$(cd "$DIR" && pwd -P)" || die "cannot open dir $DIR"
fi

# Working dir: untrusted and private to this run. A session keeps one dir per ID,
# because grok files sessions by working dir and resumes them from the same dir.
SID_ARGS=()
if [ "$SESSION" = 1 ]; then
  USER_ID="$(id -u)" || die "cannot determine current user ID"
  SESS_BASE="${TMPDIR:-/tmp}/grok-run-sessions-$USER_ID"
  if [ ! -e "$SESS_BASE" ] && [ ! -L "$SESS_BASE" ]; then
    mkdir -m 700 "$SESS_BASE" || die "cannot create session root $SESS_BASE"
  fi
  [ -d "$SESS_BASE" ] && [ ! -L "$SESS_BASE" ] && [ -O "$SESS_BASE" ] || die "invalid session root $SESS_BASE"
fi
if [ -n "$RESUME" ]; then
  WORK="$SESS_BASE/$RESUME"
  [ -d "$WORK" ] && [ ! -L "$WORK" ] && [ -O "$WORK" ] || die "no valid session dir for $RESUME (sessions live in $SESS_BASE until reboot)"
  SID="$RESUME"; SID_ARGS=(--resume "$RESUME")
elif [ "$SESSION" = 1 ]; then
  if command -v uuidgen >/dev/null; then
    SID="$(uuidgen)" || die "cannot generate session ID"
  else
    SID="$(python3 -c 'import uuid; print(uuid.uuid4())')" || die "cannot generate session ID"
  fi
  SID="$(printf '%s' "$SID" | tr 'A-Z' 'a-z')" || die "cannot lowercase session ID"
  [ -n "$SID" ] || die "empty generated session ID"
  WORK="$SESS_BASE/$SID"
  mkdir "$WORK" || die "cannot create session dir $WORK"
  SID_ARGS=(--session-id "$SID")
else
  SID=""
  WORK="$(mktemp -d "${TMPDIR:-/tmp}/grok-run.XXXXXX")" || die "cannot create working dir"
fi
[ -n "$WORK" ] || die "empty working dir"
[[ "$WORK" = /* ]] || WORK="$PWD/$WORK"
if [ -z "$OUT" ]; then
  OUT="$(mktemp "${TMPDIR:-/tmp}/grok-run.XXXXXX")" || die "cannot create output file"
  [ -n "$OUT" ] || die "empty output path"
fi
[[ "$OUT" = /* ]] || OUT="$PWD/$OUT"

# The prompt goes in a file so a prompt starting with "-" or a grok command word
# (e.g. "update") is never read as an option or subcommand.
{
  if [ -n "$DIR" ]; then
    printf 'Files for this task are under %s. Read them by absolute path with read_file, grep and list_dir.\n\n' "$DIR" || die "cannot write $OUT.prompt"
  fi
  printf '%s\n' "$PROMPT"
} > "$OUT.prompt" || die "cannot write $OUT.prompt"

# Browser guard: fail in place if a background run tries to open a sign-in tab.
GUARD="$(mktemp -d "${TMPDIR:-/tmp}/grok-guard.XXXXXX")" || die "cannot create browser guard dir"
[ -n "$GUARD" ] || die "empty browser guard dir"
[[ "$GUARD" = /* ]] || GUARD="$PWD/$GUARD"
for n in open xdg-open; do
  printf '#!/bin/sh\nexit 1\n' > "$GUARD/$n" || die "cannot write browser guard $GUARD/$n"
  chmod +x "$GUARD/$n" || die "cannot set executable permissions on $GUARD/$n"
done

# Newest plain grok-X.Y from grok's own model list (grok-models.py).
[ -n "$MODEL" ] || MODEL="$(python3 "$(dirname "$0")/grok-models.py" resolve)" || MODEL=""
MODEL="${MODEL:-grok-4.7}"

RULES="Headless delegated run. You have read-only tools and cannot edit files, run shell commands or start subagents. Put your complete answer in your final message."
NO_SEARCH="NO WEB SEARCH TOOL"
[ "$WEB" = 0 ] || RULES="$RULES This task needs live web search. If none of your own tools can search the web, don't answer from memory and don't try other routes: reply with exactly '$NO_SEARCH' and stop."
# shellcheck disable=SC2054  # the commas are inside tool lists, not separators
ARGS=(--prompt-file "$OUT.prompt" --output-format json --model "$MODEL" --effort "$EFFORT"
      --tools "$TOOLS" --disallowed-tools search_tool,use_tool --deny 'MCPTool(*)'
      --sandbox read-only --no-memory --no-auto-update --max-turns "$MAX_TURNS" --rules "$RULES")
[ "$WEB" = 1 ] || ARGS+=(--disable-web-search)
ARGS+=(${SID_ARGS[@]+"${SID_ARGS[@]}"})

echo "grok-run: class=$CLASS model=$MODEL effort=$EFFORT web=$WEB" >&2
[ -n "${TO[0]:-}" ] || echo "grok-run: running with no time limit (timeout and gtimeout are unavailable)" >&2
# Every exported *_KEY / *_TOKEN variable is unset for this call, so an API key in
# the shell can never take over from the grok.com login.
run_grok() { ( cd "$WORK" || exit 1
  for v in $(compgen -e); do case "$v" in *_KEY|*_TOKEN) unset "$v" 2>/dev/null || : ;; esac; done
  exec env GROK_CLAUDE_AGENTS_ENABLED=0 GROK_CLAUDE_HOOKS_ENABLED=0 GROK_CLAUDE_MCPS_ENABLED=0 \
    GROK_CLAUDE_RULES_ENABLED=0 GROK_CLAUDE_SKILLS_ENABLED=0 \
    GROK_CURSOR_AGENTS_ENABLED=0 GROK_CURSOR_HOOKS_ENABLED=0 GROK_CURSOR_MCPS_ENABLED=0 \
    GROK_CURSOR_RULES_ENABLED=0 GROK_CURSOR_SKILLS_ENABLED=0 \
    GROK_DISABLE_AUTOUPDATER=1 GROK_WEB_FETCH="$WEB" BROWSER="$GUARD/open" PATH="$GUARD:$PATH" \
    ${TO[@]+"${TO[@]}"} "$GROK" "${ARGS[@]}" </dev/null ) >"$OUT.json" 2>"$OUT.err"; }
# grok 2.x can fail to start its background service when another grok starts at the same
# moment (seen twice, 2026-12-24). No turn has run by then, so try again, twice at most.
for pause in 3 6 0; do
  run_grok; RC=$?
  [ "$pause" -gt 0 ] && grep -q "background service exited during startup" "$OUT.json" "$OUT.err" || break
  echo "grok-run: grok's background service did not start; trying again in $pause s" >&2
  sleep "$pause"
done
rm -rf "$GUARD"
SEARCH=""; [ "$WEB" = 0 ] || SEARCH="$NO_SEARCH"
if python3 - "$OUT" "$SID" "$RC" "$TIMEOUT" "$SEARCH" <<'PY'
import json, sys
from pathlib import Path

out = Path(sys.argv[1]); sid = sys.argv[2]; rc = int(sys.argv[3]); timeout = sys.argv[4]
no_search = sys.argv[5]  # empty unless this run asked for web search
err_tail = ""
try:
    err_tail = " | ".join(
        line for line in Path(f"{out}.err").read_text(errors="replace").splitlines()[-3:]
        if line.strip()
    )
except OSError:
    pass
try:
    d = json.loads(Path(f"{out}.json").read_text())
except (OSError, ValueError) as e:
    why = f"timed out after {timeout}s" if rc == 124 and timeout else f"exit {rc}, no JSON result ({e})"
    hint = " Not signed in? Run `grok login` in a terminal." if "sign" in err_tail.lower() or "login" in err_tail.lower() else ""
    out.write_text(f"grok-run: {why}.{hint} stderr: {err_tail}\n")
    sys.exit(1)
if not isinstance(d, dict):
    out.write_text(f"grok-run: run failed: expected a JSON object, got {type(d).__name__}. stderr: {err_tail}\n")
    sys.exit(1)
text = d.get("text") or d.get("result")
answer = text.strip() if isinstance(text, str) else ""
stop = d.get("stopReason")
msg = str(d.get("message") or d.get("error") or "")
ok = rc == 0 and not d.get("is_error") and d.get("type") != "error" and bool(answer)
if ok:
    body = answer
else:
    why = msg or f"{d.get('subtype') or d.get('type')} ({stop})"
    hint = " Not signed in? Run `grok login` in a terminal." if any(w in (msg + err_tail).lower() for w in ("sign", "login", "auth")) else ""
    body = f"grok-run: run failed: {why}.{hint} stderr: {err_tail}"
    if answer:
        body += f"\n\nPartial answer:\n{answer}"
if stop in ("max_tokens", "refusal"):
    ok = False
if ok and no_search and no_search.lower() in answer.lower()[:200]:
    body = ("grok-run: Grok had no web search tool in this run, so nothing was looked up. "
            "Check for disable_web_search in ~/.grok/config.toml and that `grok` itself can search; "
            "the other classes work without it.")
    ok = False
if sid and ok:
    returned_sid = d.get("sessionId") or d.get("session_id")
    if not returned_sid:
        body = f"grok-run: Grok did not return a session ID, expected {sid}"
        ok = False
    elif returned_sid != sid:
        body = f"grok-run: Grok returned session {returned_sid!r}, expected {sid}"
        ok = False
if stop and stop != "end_turn":
    body += f"\n\ngrok-run: stop reason {stop} (refusal, token cap or turn cap: treat as incomplete)"
out.write_text(body + "\n")
try:
    usage = d.get("usage") or {}
    duration = d.get("duration_ms") or 0
    turns = d.get("num_turns")
    cost = d.get("total_cost_usd")
    print(f"grok-run: {d.get('subtype')} ({stop}) in {duration / 1000:.0f}s, "
          f"{turns if turns is not None else '?'} turns, {usage.get('total_tokens', '?')} tokens"
          + (f", API-equivalent ${cost:.3f} (SuperGrok bills its weekly allowance, not this)" if cost else ""),
          file=sys.stderr)
except Exception:
    pass
if sid and ok:
    print(f"SESSION={sid}")
sys.exit(0 if ok else 1)
PY
then STATUS=0; else STATUS=1; fi
echo "OUT=$OUT"
exit $STATUS
