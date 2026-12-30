#!/usr/bin/env bash
# agy-run.sh — run one headless Antigravity CLI (agy) task on a Google AI Pro or Ultra
# subscription (Google account login, never an API key) and hand the answer back.
#
# Usage: agy-run.sh [options] <class> "<full-context prompt>"
# Classes (model ids from `agy models`, verified 2026-12-30 on agy 1.6.6):
#   prose    Gemini 4 Neon (Medium)      drafting, rewriting, voice and tone critique
#   review   Gemini 4 Neon (Medium)      second opinion or critique of a draft, plan, argument or code
#   hardest  Gemini 4 Carbon (High)      two reviewers disagree on a blocking point, or one last
#                                        red team before something you can't undo
#   task     Orchestrator (Neon)         multi-step investigation of a -C folder: Neon plans
#                                        and judges, a faster Gemini model does the reading
#   fast     Gemini Helium (Low)         mechanical work, extraction, big-file reads
#   image    Gemini 4 Neon (Medium)      images: the model writes the brief and agy's
#                                        image tool renders it (the renderer is fixed)
# Neon is the default. Carbon is Google's strongest model and uses several times more
# of the shared quota per task, so only `hardest` reaches it (and `task --escalate`,
# where Carbon plans). Neon, Carbon and Helium share agy's "Gemini Models" quota
# (5 hours + weekly; `agy usage` shows it).
# Options:
#   --escalate     one rung up: prose, review and image -> Neon (High),
#                  task -> Orchestrator (Carbon), fast -> Helium (Medium);
#                  hardest has no higher rung
#   --model <id>   override the class model (any id from `agy models`); wins over --escalate
#   --session      print SESSION=<conversation id> for later follow-ups
#   --resume <id>  send a follow-up in that conversation and print SESSION again
#   -C <dir>       folder agy works in (default: a fresh empty temp dir)
#   -o <file>      output file (default: mktemp)
#
# What a run can reach. The wrapper defines its own agy agent for each call, in a temp
# folder, so your global rules, skills, plugins and MCP servers don't load (that also cut
# a one-line call from 24,000 input tokens to 5,400 here). It also pins two settings for
# this call only, whatever your own agy settings say, so a run can't write outside its
# working folder and nothing is approved wholesale.
#   without -C   reads and web search only: no shell, no file edits
#   with -C      a shell and file edits too, and agy can write in that folder. Pass a
#                folder it may change, or a copy. Writes outside it fail ("operation not
#                permitted", checked 2026-12-30 on macOS).
#   image        same as -C, so the picture can be saved
# agy sees nothing of the calling conversation. Denied actions are listed in OUT.
# Stdout: SESSION=<id> (with --session or --resume), then OUT=<file> last. Read OUT.
# Exit status: 0 on success, 1 when the run failed (reason in OUT), 2 on bad usage.
set -uo pipefail
umask 077
case "${1:-}" in -h|--help) sed -n '2,/^set /{/^set /d;s/^# \{0,1\}//;p;}' "${BASH_SOURCE[0]}"; exit 0 ;; esac
die() { echo "agy-run: $*" >&2; exit 2; }

MODEL="" DIR="" OUT="" SESSION=0 RESUME="" ESCALATE=0
while [ $# -gt 2 ]; do
  case "$1" in
    --escalate) ESCALATE=1; shift ;;
    --model) MODEL="$2"; shift 2 ;;
    --session) SESSION=1; shift ;;
    --resume)
      [ -n "$2" ] || die "empty conversation ID"
      SESSION=1 RESUME="$2"; shift 2 ;;
    -C) DIR="$2"; shift 2 ;;
    -o) OUT="$2"; shift 2 ;;
    *) die "unknown option $1" ;;
  esac
done
[ $# -eq 2 ] || die "usage: agy-run.sh [--session | --resume id] [--escalate] [--model id] [-C dir] [-o file] <prose|review|hardest|task|fast|image> \"<prompt>\""
CLASS="$1" PROMPT="$2"
# DEF is the class model, ESC the --escalate rung.
case "$CLASS" in
  prose)   DEF=gemini-4-neon-medium         ESC=gemini-4-neon-high ;;
  review)  DEF=gemini-4-neon-medium         ESC=gemini-4-neon-high ;;
  hardest) DEF=gemini-4-carbon-high         ESC=gemini-4-carbon-high ;;
  task)    DEF=gemini-pro-orchestrator-neon ESC=gemini-pro-orchestrator ;;
  fast)    DEF=gemini-helium-low            ESC=gemini-helium-medium ;;
  image)   DEF=gemini-4-neon-medium         ESC=gemini-4-neon-high ;;
  *) die "unknown class $CLASS" ;;
esac
if [ "$ESCALATE" = 1 ]; then
  if [ -n "$MODEL" ]; then
    echo "agy-run: --model $MODEL wins over --escalate" >&2
  elif [ "$CLASS" = hardest ]; then
    echo "agy-run: hardest is already the top rung (Carbon High); --escalate changes nothing" >&2
  else
    DEF="$ESC"
  fi
fi
MODEL="${MODEL:-$DEF}"
command -v agy >/dev/null || die "agy is not installed: see https://antigravity.google/docs/cli/install , then start agy once and sign in"
command -v python3 >/dev/null || die "python3 is not installed; this script needs it to read agy's result"
# This run's own agent definition lives in a temp folder, which is also the working
# folder when there is no -C.
LEAN="$(mktemp -d "${TMPDIR:-/tmp}/agy-run.XXXXXX")" || die "cannot create working directory"
TOOLS='"view_file", "search_web"' ADD=()
if [ -n "$DIR" ] || [ "$CLASS" = image ]; then
  TOOLS="$TOOLS, \"run_command\", \"write_to_file\", \"replace_file_content\", \"generate_image\""
fi
if [ -n "$DIR" ]; then ADD=(--add-dir "$LEAN"); else DIR="$LEAN"; fi
[ -d "$DIR" ] || die "no such dir $DIR"
mkdir -p "$LEAN/.agents/agents" && cat > "$LEAN/.agents/agents/delegated-worker.md" <<AGENT || die "cannot write the agent file in $LEAN"
---
name: delegated-worker
description: One scripted run, without this machine's rules, skills, plugins or MCP servers.
mainAgent: true
subagent: false
tools: [$TOOLS]
inheritMcp: false
inheritCustomizations: false
---

Follow the user's prompt directly, using only the files and context it names. Nobody can answer a question, so put the complete answer in your final message.
AGENT
if [ -z "$OUT" ]; then
  OUT="$(mktemp "${TMPDIR:-/tmp}/agy-run.XXXXXX")" || die "cannot create output file"
fi
[ -n "$OUT" ] || die "empty output path"

echo "agy-run: class=$CLASS model=$MODEL folder=$DIR" >&2
# --print=<prompt> goes last: agy's -p takes the next word as its prompt, so
# `-p --model X` fails, and the equals form keeps a prompt starting with "-"
# from being read as a flag.
ARGS=(--agent delegated-worker --model "$MODEL" --output-format json --disable-slash-commands
      --settings '{"toolPermission":"request-review","allowNonWorkspaceAccess":false}'
      ${ADD[@]+"${ADD[@]}"})
[ -n "$RESUME" ] && ARGS+=("--conversation=$RESUME")
# Every exported *_KEY / *_TOKEN variable is unset for this call so an API key in
# the shell can't take over from the subscription login (agy keeps its own login
# in the OS keychain and needs none of them).
( cd "$DIR" || exit 1
  for v in $(compgen -e); do case "$v" in *_KEY|*_TOKEN) unset "$v" 2>/dev/null || : ;; esac; done
  exec agy "${ARGS[@]}" --print="$PROMPT" </dev/null ) >"$OUT.json" 2>"$OUT.err"
RC=$?
if python3 - "$OUT" "$SESSION" "$RESUME" "$RC" <<'PY'
import json, sys
from pathlib import Path

output = Path(sys.argv[1])
want_session = sys.argv[2] == "1"
resume = sys.argv[3]
exit_code = int(sys.argv[4])
try:
    d = json.loads(Path(f"{output}.json").read_text())
except (OSError, ValueError) as error:
    output.write_text(f"agy-run: no JSON result ({error}); see {output}.err\n")
    sys.exit(1)
if not isinstance(d, dict):
    output.write_text(f"agy-run: expected a JSON object; see {output}.json\n")
    sys.exit(1)

status = d.get("status")
answer = d.get("response")
has_answer = isinstance(answer, str) and bool(answer.strip())
ok = exit_code == 0 and status == "SUCCESS" and has_answer
conversation = d.get("conversation_id")
session_failed = want_session and ok and (not conversation or (resume and conversation != resume))
ok = ok and not session_failed
if ok:
    body = answer
else:
    error = d.get("error")
    error_lines = str(error).splitlines() if error is not None else []
    detail = error_lines[0] if error_lines else f"see {output}.err"
    if session_failed:
        session_error = "Antigravity did not return the requested conversation ID"
        detail = f"{detail}; {session_error}" if error_lines else session_error
    response_note = "" if has_answer else ", no response"
    body = f"agy-run: status {status}{response_note}: {detail}"
    if has_answer:
        body += f"\n\nPartial answer:\n{answer}"

actions = d.get("denied_actions")
if isinstance(actions, list):
    denied = ", ".join(
        str(action.get("action", "?")) for action in actions if isinstance(action, dict)
    )
    if denied:
        body += f"\n\nagy-run: denied actions: {denied}"
output.write_text(body + "\n")
try:
    usage = d.get("usage") or {}
    duration = d.get("duration_seconds") or 0
    print(f"agy-run: {status} in {duration:.0f}s, {usage.get('total_tokens', '?')} tokens", file=sys.stderr)
except Exception:
    pass
if want_session and ok:
    print(f"SESSION={conversation}")
sys.exit(0 if ok else 1)
PY
then STATUS=0; else STATUS=1; fi
rm -rf "$LEAN/.agents"
rmdir "$LEAN" 2>/dev/null  # keeps the folder when agy left a file in it, such as an image
echo "OUT=$OUT"
exit $STATUS
