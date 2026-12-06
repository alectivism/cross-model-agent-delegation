#!/usr/bin/env bash
# grok-run.sh — run one headless Grok Build CLI (`grok`) task on a SuperGrok
# subscription (grok.com login kept by grok in ~/.grok, never an API key) and hand
# the answer back.
#
# Usage: grok-run.sh [options] <class> "<full-context prompt>"
# Classes (model ids from `grok models`, verified 2026-12-04 on grok 1.0.100):
#   review    newest grok, medium   fourth-family second opinion or approval on a draft, plan, argument or code
#   prose     newest grok, medium   critique of reader-facing prose; candidate wording as reference only
#   research  newest grok, medium   live web + X (Twitter) search, recency checks, "what are people saying"
#   task      newest grok, medium   multi-step read-only investigation of the files under -C
#   fast      newest grok, low      extraction, classification, mechanical reads
# "Newest grok" = grok-models.py resolve: the highest plain grok-X.Y in `grok models`
# (grok-4.7 on 2026-12-04), cached 24h. GROK_MODEL=<slug> or --model overrides.
# grok-<version>-build-fast is faster but costs twice the usage; pass it with --model only when speed matters.
# Options:
#   --model <id>      override the class model (any id from `grok models`)
#   --effort <level>  low | medium | high | xhigh (override the class effort)
#   --web             allow web + X search in a class that has it off (all but research)
#   --session         print SESSION=<id> for later follow-ups
#   --resume <id>     send a follow-up in that session and print SESSION again
#   -C <dir>          folder Grok may read (absolute paths); it never becomes the working dir
#   -o <file>         output file (default: mktemp)
#   --timeout <sec>   kill the run after this long (default 1800; needs timeout or gtimeout)
#   --max-turns <n>   cap on agent turns (default 40)
#
# Every run is read-only by construction:
#   - built-in tools limited to read_file, grep, list_dir (+ web_fetch for research);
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
die() { echo "grok-run: $*" >&2; exit 2; }

MODEL="" EFFORT="" DIR="" OUT="" SESSION=0 RESUME="" WEB=0 TIMEOUT=1800 MAX_TURNS=40
while [ $# -gt 2 ]; do
  case "$1" in
    --model) MODEL="$2"; shift 2 ;;
    --effort) EFFORT="$2"; shift 2 ;;
    --web) WEB=1; shift ;;
    --session) SESSION=1; shift ;;
    --resume)
      [ -n "$2" ] || die "empty session ID"
      SESSION=1 RESUME="$2"; shift 2 ;;
    -C) DIR="$2"; shift 2 ;;
    -o) OUT="$2"; shift 2 ;;
    --timeout) TIMEOUT="$2"; shift 2 ;;
    --max-turns) MAX_TURNS="$2"; shift 2 ;;
    *) die "unknown option $1" ;;
  esac
done
[ $# -eq 2 ] || die "usage: grok-run.sh [--session | --resume id] [--model id] [--effort e] [--web] [-C dir] [-o file] <review|prose|research|task|fast> \"<prompt>\""
CLASS="$1" PROMPT="$2"
TOOLS="read_file,grep,list_dir"
case "$CLASS" in
  review)   DEF_EFFORT=medium ;;
  prose)    DEF_EFFORT=medium ;;
  research) DEF_EFFORT=medium WEB=1 TOOLS="$TOOLS,web_fetch" ;;
  task)     DEF_EFFORT=medium ;;
  fast)     DEF_EFFORT=low ;;
  *) die "unknown class $CLASS" ;;
esac
# Newest plain grok-X.Y from grok's own model list (grok-models.py), so a release needs no edit.
[ -n "$MODEL" ] || MODEL="$(python3 "$(dirname "$0")/grok-models.py" resolve)" || MODEL=""
MODEL="${MODEL:-grok-4.7}" EFFORT="${EFFORT:-$DEF_EFFORT}"
case "$EFFORT" in low|medium|high|xhigh) ;; *) die "effort must be low, medium, high or xhigh" ;; esac
GROK="${GROK_PATH:-$HOME/.grok/bin/grok}"
[ -x "$GROK" ] || GROK="$(command -v grok)" || die "grok not installed"
[ -e "$HOME/.grok/auth.json" ] || die "not signed in to grok.com: run \`grok login\` once in a terminal"
if [ -n "$DIR" ]; then
  [ -d "$DIR" ] || die "no such dir $DIR"
  DIR="$(cd "$DIR" && pwd -P)" || die "cannot open dir $DIR"
fi

# Working dir: untrusted and private to this run. A session keeps one dir per ID,
# because grok files sessions by working dir and resumes them from the same dir.
SESS_BASE="${TMPDIR:-/tmp}/grok-run-sessions"
SID_ARGS=()
if [ -n "$RESUME" ]; then
  WORK="$SESS_BASE/$RESUME"
  [ -d "$WORK" ] || die "no session dir for $RESUME (sessions live in $SESS_BASE until reboot)"
  SID="$RESUME"; SID_ARGS=(--resume "$RESUME")
elif [ "$SESSION" = 1 ]; then
  SID="$(uuidgen | tr 'A-Z' 'a-z')"
  WORK="$SESS_BASE/$SID"; mkdir -p "$WORK"
  SID_ARGS=(--session-id "$SID")
else
  SID=""; WORK="$(mktemp -d "${TMPDIR:-/tmp}/grok-run.XXXXXX")"
fi
OUT="${OUT:-$(mktemp "${TMPDIR:-/tmp}/grok-run.XXXXXX")}"

# The prompt goes in a file so a prompt starting with "-" or a grok command word
# (e.g. "update") is never read as an option or subcommand.
{
  if [ -n "$DIR" ]; then
    printf 'Files for this task are under %s. Read them by absolute path with read_file, grep and list_dir.\n\n' "$DIR"
  fi
  printf '%s\n' "$PROMPT"
} > "$OUT.prompt"

RULES="Headless delegated run. You have read-only tools and cannot edit files, run shell commands or start subagents. Put your complete answer in your final message."
ARGS=(--prompt-file "$OUT.prompt" --output-format json --model "$MODEL" --effort "$EFFORT"
      --tools "$TOOLS" --disallowed-tools search_tool,use_tool --deny 'MCPTool(*)'
      --sandbox read-only --no-memory --no-auto-update --max-turns "$MAX_TURNS" --rules "$RULES")
[ "$WEB" = 1 ] || ARGS+=(--disable-web-search)
ARGS+=(${SID_ARGS[@]+"${SID_ARGS[@]}"})

# Browser guard: if the login has lapsed, a sign-in must not open a browser tab
# from a background run; it fails and says so instead.
GUARD="$(mktemp -d "${TMPDIR:-/tmp}/grok-guard.XXXXXX")"
# macOS ships no `timeout`; use coreutils' timeout or gtimeout when present.
TO=()
if command -v timeout >/dev/null; then TO=(timeout "$TIMEOUT")
elif command -v gtimeout >/dev/null; then TO=(gtimeout "$TIMEOUT"); fi
for n in open xdg-open; do printf '#!/bin/sh\nexit 1\n' > "$GUARD/$n"; chmod +x "$GUARD/$n"; done
# Every exported *_KEY / *_TOKEN variable is unset for this call, so an API key in
# the shell can never take over from the grok.com login.
( cd "$WORK" && for v in $(compgen -e); do case "$v" in *_KEY|*_TOKEN) unset "$v" 2>/dev/null || : ;; esac; done
  exec env GROK_CLAUDE_AGENTS_ENABLED=0 GROK_CLAUDE_HOOKS_ENABLED=0 GROK_CLAUDE_MCPS_ENABLED=0 \
    GROK_CLAUDE_RULES_ENABLED=0 GROK_CLAUDE_SKILLS_ENABLED=0 \
    GROK_CURSOR_AGENTS_ENABLED=0 GROK_CURSOR_HOOKS_ENABLED=0 GROK_CURSOR_MCPS_ENABLED=0 \
    GROK_CURSOR_RULES_ENABLED=0 GROK_CURSOR_SKILLS_ENABLED=0 \
    GROK_DISABLE_AUTOUPDATER=1 BROWSER="$GUARD/open" PATH="$GUARD:$PATH" \
    ${TO[@]+"${TO[@]}"} "$GROK" "${ARGS[@]}" </dev/null ) >"$OUT.json" 2>"$OUT.err"
RC=$?
rm -rf "$GUARD"
if python3 - "$OUT" "$SID" "$RC" "$TIMEOUT" <<'PY'
import json, sys
from pathlib import Path

out = Path(sys.argv[1]); sid = sys.argv[2]; rc = int(sys.argv[3]); timeout = sys.argv[4]
err_tail = ""
try:
    err_tail = " | ".join(l for l in Path(f"{out}.err").read_text().splitlines()[-3:] if l.strip())
except OSError:
    pass
try:
    d = json.loads(Path(f"{out}.json").read_text())
except (OSError, ValueError) as e:
    why = f"timed out after {timeout}s" if rc == 124 else f"exit {rc}, no JSON result ({e})"
    hint = " Not signed in? Run `grok login` in a terminal." if "sign" in err_tail.lower() or "login" in err_tail.lower() else ""
    out.write_text(f"grok-run: {why}.{hint} stderr: {err_tail}\n")
    sys.exit(1)
answer = (d.get("text") or d.get("result") or "").strip()
stop = d.get("stopReason")
msg = d.get("message") or d.get("error") or ""
ok = rc == 0 and not d.get("is_error") and d.get("type") != "error" and bool(answer)
if ok:
    body = answer
else:
    why = msg or f"{d.get('subtype') or d.get('type')} ({stop})"
    hint = " Not signed in? Run `grok login` in a terminal." if any(w in (msg + err_tail).lower() for w in ("sign", "login", "auth")) else ""
    body = f"grok-run: run failed: {why}.{hint} stderr: {err_tail}"
    if answer:
        body += f"\n\nPartial answer:\n{answer}"
if stop and stop != "end_turn":
    body += f"\n\ngrok-run: stop reason {stop} (refusal, token cap or turn cap: treat as incomplete)"
    ok = False if stop in ("max_tokens", "refusal") else ok
if sid and ok and d.get("sessionId") not in (None, sid):
    body = f"grok-run: Grok returned session {d.get('sessionId')}, expected {sid}"
    ok = False
out.write_text(body + "\n")
if sid and ok:
    print(f"SESSION={sid}")
u = d.get("usage") or {}
cost = d.get("total_cost_usd")
print(f"grok-run: {d.get('subtype')} ({stop}) in {d.get('duration_ms', 0) / 1000:.0f}s, "
      f"{d.get('num_turns', '?')} turns, {u.get('total_tokens', '?')} tokens"
      + (f", API-equivalent ${cost:.3f} (SuperGrok bills its weekly allowance, not this)" if cost else ""),
      file=sys.stderr)
sys.exit(0 if ok else 1)
PY
then STATUS=0; else STATUS=1; fi
echo "OUT=$OUT"
exit $STATUS
