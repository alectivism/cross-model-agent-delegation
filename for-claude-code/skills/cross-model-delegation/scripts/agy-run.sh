#!/usr/bin/env bash
# agy-run.sh — run one headless Antigravity CLI (agy) task on a Google AI Pro or Ultra
# subscription (Google account login, never an API key) and hand the answer back.
#
# Usage: agy-run.sh [options] <class> "<full-context prompt>"
# Classes (model ids from `agy models`, verified 2026-12-06 on agy 1.5.25):
#   prose    Gemini 4 Neon (Medium)      drafting, rewriting, voice and tone critique
#   review   Gemini 4 Neon (High)        second opinion or critique of a draft, plan, argument or code
#   hardest  Gemini 4 Carbon (High)      the hardest reasoning: a consequential review, long
#                                        multi-constraint analysis, security or science questions
#   task     Orchestrator (Neon)         multi-step investigation of a -C folder:
#                                        Neon plans and judges, Gemini 4 Hydrogen does the reading
#   fast     Gemini 4 Hydrogen (Low)     mechanical work, extraction, big-file reads
#   image    Gemini 4 Neon (Medium)      images: the model writes the brief and agy's
#                                        image tool renders it (the renderer is fixed)
# Neon is the default model for writing, review and planning. Carbon is Google's
# strongest model and uses more of the shared quota per task, so it runs only on
# `hardest` or --escalate. Neon, Carbon and Hydrogen share agy's
# "Gemini Models" quota (5h + weekly). agy 1.5.24 and later list no standalone
# Argon or Gemini 3.8 Flash.
# Options:
#   --escalate     one rung up: prose -> Neon (High), review -> Carbon (High),
#                  task -> Orchestrator (Carbon), fast -> Hydrogen (Medium),
#                  image -> Carbon (High); hardest has no higher rung
#   --model <id>   override the class model (any id from `agy models`); wins over --escalate
#   --session      print SESSION=<conversation id> for later follow-ups
#   --resume <id>  send a follow-up in that conversation and print SESSION again
#   -C <dir>       working directory agy may read (default: a fresh empty temp dir)
#   -o <file>      output file (default: mktemp)
#
# agy sees nothing of the calling conversation and has none of Claude's MCP servers
# or skills. Headless agy (1.5.12 to 1.5.25) reads and writes freely inside its
# working dir and denies writes outside it. In the wrapper's default dir, a fresh
# mktemp dir under $TMPDIR (/var/folders/... on macOS), every write was denied in
# about 10 runs, so default runs are read-only in practice. A -C dir is writable:
# pass -C only for a dir agy may change, or a copy. permissions.allow grants via
# --settings and the trustedWorkspaces list did not change this. Denied actions
# are listed in OUT.
# Stdout: SESSION=<id> (with --session or --resume), then OUT=<file> last. Read OUT.
# Exit status: 0 on success, 1 when the run failed (reason in OUT), 2 on bad usage.
set -uo pipefail
umask 077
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
  review)  DEF=gemini-4-neon-high           ESC=gemini-4-carbon-high ;;
  hardest) DEF=gemini-4-carbon-high         ESC=gemini-4-carbon-high ;;
  task)    DEF=gemini-pro-orchestrator-neon ESC=gemini-pro-orchestrator ;;
  fast)    DEF=gemini-4-hydrogen-low        ESC=gemini-4-hydrogen-medium ;;
  image)   DEF=gemini-4-neon-medium         ESC=gemini-4-carbon-high ;;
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
command -v agy >/dev/null || die "agy not installed"
if [ -z "$DIR" ]; then
  DIR="$(mktemp -d "${TMPDIR:-/tmp}/agy-run.XXXXXX")" || die "cannot create working directory"
fi
[ -d "$DIR" ] || die "no such dir $DIR"
if [ -z "$OUT" ]; then
  OUT="$(mktemp "${TMPDIR:-/tmp}/agy-run.XXXXXX")" || die "cannot create output file"
fi
[ -n "$OUT" ] || die "empty output path"

# --print=<prompt> goes last: agy's -p takes the next word as its prompt, so
# `-p --model X` fails, and the equals form keeps a prompt starting with "-"
# from being read as a flag.
ARGS=(--model "$MODEL" --output-format json)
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
echo "OUT=$OUT"
exit $STATUS
