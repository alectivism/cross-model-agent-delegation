#!/usr/bin/env bash
# codex-run.sh — deterministic wrapper for driving Codex CLI as a subagent.
# The caller classifies the task; this script owns model, effort, sandbox,
# MCP suppression, auth hygiene, and output handling. Never hand-roll flags.
#
# Usage:
#   codex-run.sh <task-class> [options] "<full-context prompt>"
#
# Models are NOT pinned here. Each class maps to a TIER, and codex-models.sh
# resolves the tier by model FAMILY against Codex's live catalog
# ($CODEX_HOME/models_cache.json, refreshed on every codex run), newest
# generation first, so a new release is picked up automatically:
#   frontier  newest Astra  (2026-09-22: gpt-6-astra)  biggest, several times Sol's usage per call
#   standard  newest Sol    (2026-09-22: gpt-6-sol)    everyday workhorse
#   fast      newest Luna   (2026-09-22: gpt-6-luna)   cheap leaf MODEL. A model
#             choice, not a speed setting; nothing to do with --priority.
#
# Task classes (tier / effort / sandbox). Astra is reserved for judgment calls
# where a wrong verdict is expensive; everything else runs on Sol.
#   commit     fast     / low    / read-only        commit msgs, renames, trivial mechanical
#   implement  standard / medium / workspace-write  bounded code change (leaf task)
#   explore    standard / medium / read-only        ambiguous, needs repo exploration or judgment
#   ingest     standard / medium / read-only        long-context read-heavy extraction
#   review     frontier / medium / read-only        adversarial review, verdicts, architecture
#   hardest    frontier / high   / read-only        after another class failed, or genuinely hardest
#   prose      standard / medium / read-only        readability / copy editing of reader-facing prose,
#                                                   second-model plain-language review
#
# Options:
#   --escalate      one rung up (commit->medium, implement/explore/ingest/prose
#                   ->frontier medium, review->high, hardest->xhigh). Never ultra.
#   --effort <e>    override effort only (low|medium|high|xhigh|max|ultra); model
#                   stays tier-resolved; caller must state why. Applied after
#                   --escalate. Validated against the model's supported list.
#                   `ultra` = max reasoning + automatic sub-agent delegation:
#                   heavier on quota than a single call; opt-in only via `--effort ultra`.
#   --model <slug>  pin an explicit catalog slug for this call (A/B runs,
#                   reproducing an old result). Caller must state why.
#   --priority      request the PRIORITY ("Fast") service tier. Bills 2x included
#                   usage on GPT-6.2 Astra/Sol and 2.5x on older models (2x on
#                   purchased credits); about 1.5x speed on GPT-6.2 Astra (2026-12-06).
#                   Unrelated to the `fast` MODEL tier (luna). Off by default.
#                   Default is service_tier="default" to conserve quota.
#   --write         force workspace-write sandbox
#   --web           enable built-in web search (stays MCP-free)
#   -C <dir>        repo/working dir (passed to codex -C)
#   -o <file>       output file (default: mktemp under $TMPDIR)
#   --schema <file> JSON Schema file constraining the model's final message
#                   (codex --output-schema); the OUT file then holds strict JSON
#   --img <file>    attach an image to the initial prompt (codex -i). Repeatable:
#                   pass --img once per file. Use for table/figure pages so the
#                   model reads them multimodally instead of from stripped text.
#   --session       print SESSION=<uuid> so a follow-up can continue this conversation
#   --resume <id>   continue that Codex conversation (codex exec resume); prints
#                   SESSION again. Keep the class and -C of the first call. Needs jq.
#
# Prints the output file path on the last line as OUT=<path> (after SESSION=<id>
# when asked). Read that file; NEVER pipe codex stdout through head/tail (silent
# truncation, 2026-07-14). Exits 0 on success, 1 on run failure, or 2 on usage
# or setup failure.

set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
MODELS="$HERE/codex-models.sh"

die() { echo "codex-run: $*" >&2; exit 2; }

[ $# -ge 2 ] || die "usage: codex-run.sh <commit|implement|explore|ingest|review|hardest|prose> [--escalate] [--effort E] [--model SLUG] [--priority] [--verbosity V] [--ctx-mgmt] [--write] [--web] [-C dir] [-o file] [--schema file] [--img file]... [--session | --resume id] \"<prompt>\""

CLASS="$1"; shift
ESCALATE=0 WRITE=0 WEB=0 PRIORITY=0 CTX_MGMT=0 VERBOSITY="" DIR="" OUT="" EFFORT_OVERRIDE="" MODEL_OVERRIDE="" SCHEMA=""
IMAGES=()
SESSION=0 RESUME=""
while [ $# -gt 1 ]; do
  case "$1" in
    --escalate)  ESCALATE=1; shift ;;
    --effort)    EFFORT_OVERRIDE="$2"; shift 2 ;;
    --model)     MODEL_OVERRIDE="$2"; shift 2 ;;
    --priority)  PRIORITY=1; shift ;;
    --fast-tier) PRIORITY=1
                 echo "codex-run: --fast-tier is now --priority (it selects the PRIORITY SERVICE TIER, not the fast/luna model tier)" >&2
                 shift ;;
    --verbosity) case "$2" in low|medium|high) VERBOSITY="$2" ;;
                   *) die "invalid --verbosity: $2 (low|medium|high)" ;; esac
                 shift 2 ;;
    --ctx-mgmt)  CTX_MGMT=1; shift ;;
    --write)     WRITE=1; shift ;;
    --web)       WEB=1; shift ;;
    -C)          DIR="$2"; shift 2 ;;
    -o)          OUT="$2"; shift 2 ;;
    --schema)    SCHEMA="$2"; shift 2 ;;
    --img)       [ -f "$2" ] || die "--img file not found: $2"; IMAGES+=("$2"); shift 2 ;;
    --session)   SESSION=1; shift ;;
    --resume)    [ "$#" -ge 3 ] || die "--resume needs a session ID and a prompt"
                 RESUME="$2"
                 [[ "$RESUME" =~ ^[[:xdigit:]]{8}-[[:xdigit:]]{4}-[[:xdigit:]]{4}-[[:xdigit:]]{4}-[[:xdigit:]]{12}$ ]] || die "--resume needs a Codex session UUID"
                 SESSION=1; shift 2 ;;
    *)           die "unknown option: $1" ;;
  esac
done
PROMPT="$1"
[ -n "$PROMPT" ] || die "empty prompt"
if [ "$SESSION" = 1 ]; then
  command -v jq >/dev/null || die "jq is required for --session and --resume"
fi

SANDBOX="read-only"
case "$CLASS" in
  commit)    TIER=fast;     EFFORT=low ;;
  implement) TIER=standard; EFFORT=medium; SANDBOX="workspace-write" ;;
  explore)   TIER=standard; EFFORT=medium ;;
  ingest)    TIER=standard; EFFORT=medium ;;
  review)    TIER=frontier; EFFORT=medium ;;
  hardest)   TIER=frontier; EFFORT=high ;;
  prose)     TIER=standard; EFFORT=medium ;;
  *) die "unknown task class: $CLASS" ;;
esac

if [ "$ESCALATE" = 1 ]; then
  case "$CLASS" in
    commit)    TIER=fast;     EFFORT=medium ;;
    implement) TIER=frontier; EFFORT=medium ;;
    explore)   TIER=frontier; EFFORT=medium ;;
    ingest)    TIER=frontier; EFFORT=medium ;;
    review)    EFFORT=high ;;
    hardest)   EFFORT=xhigh ;;
    prose)     TIER=frontier; EFFORT=medium ;;
  esac
fi

if [ -n "$MODEL_OVERRIDE" ]; then
  MODEL="$MODEL_OVERRIDE"; SOURCE="--model override"
else
  MODEL="$("$MODELS" resolve "$TIER")" || die "model resolution failed for tier $TIER"
  SOURCE="tier=$TIER"
fi

if [ -n "$EFFORT_OVERRIDE" ]; then
  case "$EFFORT_OVERRIDE" in
    low|medium|high|xhigh|max|ultra) EFFORT="$EFFORT_OVERRIDE" ;;
    *) die "invalid --effort: $EFFORT_OVERRIDE" ;;
  esac
fi
# Validate effort against the catalog (e.g. luna has no `ultra`). An unsupported
# effort steps down to the nearest supported level below it, or up to the lowest
# supported one, rather than letting the API reject the call.
SUPPORTED=" $("$MODELS" efforts "$MODEL" | tr '\n' ' ')"
if [ -n "${SUPPORTED// /}" ] && [[ "$SUPPORTED" != *" $EFFORT "* ]]; then
  WANT="$EFFORT" EFFORT="" BELOW=0
  for e in ultra max xhigh high medium low; do
    if [ "$e" = "$WANT" ]; then BELOW=1; continue; fi
    if [ "$BELOW" = 1 ] && [[ "$SUPPORTED" = *" $e "* ]]; then EFFORT="$e"; break; fi
  done
  if [ -z "$EFFORT" ]; then
    for e in low medium high xhigh max ultra; do
      if [[ "$SUPPORTED" = *" $e "* ]]; then EFFORT="$e"; break; fi
    done
  fi
  [ -n "$EFFORT" ] || EFFORT="$WANT"   # the catalog lists only levels this wrapper doesn't know
  echo "codex-run: effort '$WANT' unsupported on $MODEL (supports:$SUPPORTED); using $EFFORT" >&2
fi

[ "$WRITE" = 1 ] && SANDBOX="workspace-write"
if [ -z "$OUT" ]; then
  OUT="$(mktemp "${TMPDIR:-/tmp}/codex-run.XXXXXX")" && [ -n "$OUT" ] || die "could not allocate OUT"
fi
SERVICE_TIER="default"
if [ "$PRIORITY" = 1 ]; then
  SERVICE_TIER="priority"
  # 2x included usage on GPT-6.2, 2.5x on older models (2x purchased credits);
  # OpenAI documents about 1.5x speed on GPT-6.2 Astra.
  # Rarely worth it for delegated background work, so it must be asked for explicitly.
  echo "codex-run: WARNING --priority bills 2x-2.5x subscription usage, depending on the model" >&2
fi

# --strict-config makes codex REJECT unknown -c keys instead of ignoring them.
# Added 2026-09-16 and it immediately caught `preferred_auth_method`, which was
# removed from codex somewhere before 0.153.4 (0 occurrences in the binary) and
# had been silently dropped on every call since. Dropping key variables below
# is what actually forces subscription auth, so nothing was broken by its loss --
# but nothing would have told us either. Keep --strict-config: a key that gets
# renamed upstream should fail loudly, not quietly un-pin effort or service_tier.
#
# --ignore-user-config is the real MCP/plugin kill switch. -c 'mcp_servers={}'
# is a no-op: TOML table overrides MERGE, verified via `codex mcp list` 2026-07-15.
# Auth still resolves via CODEX_HOME. Everything config.toml provided (model,
# effort, sandbox, service_tier) is re-pinned explicitly below. service_tier
# matters: the catalog marks every model default_service_tier="priority"
# ("Fast: 2x speed, increased usage"), which --ignore-user-config would let
# through and burn quota at ~2x.
# multi_agent_v2 flags: v2-parent models (astra, sol, terra per the catalog's
# multi_agent_version) get "collab" spawn tools that HIDE model/reasoning_effort
# by default (openai/codex#31814); these restore them so an orchestrator can
# route leaves. Verified on sol 2026-07-16.
ARGS=(exec --ignore-user-config --strict-config -m "$MODEL"
  -c "model_reasoning_effort=\"$EFFORT\""
  -c "service_tier=\"$SERVICE_TIER\""
  -c 'features.multi_agent_v2.hide_spawn_agent_metadata=false'
  -c 'features.multi_agent_v2.tool_namespace="agents"'
  -s "$SANDBOX"
  -o "$OUT")
[ "$WEB" = 1 ] && ARGS+=(-c 'tools.web_search=true')
[ -n "$VERBOSITY" ] && ARGS+=(-c "model_verbosity=\"$VERBOSITY\"")
# Experimental: keeps notes + searchable history instead of squeezing everything
# into one summary at each compaction. Worth it on long ingest/hardest runs where
# repeated compaction loses detail. Opt-in because it is experimental.
[ "$CTX_MGMT" = 1 ] && ARGS+=(-c 'features.context_management.experimental_mode=true')
if [ -n "$SCHEMA" ]; then
  [ -f "$SCHEMA" ] || die "--schema file not found: $SCHEMA"
  ARGS+=(--output-schema "$SCHEMA")
fi
# -i/--image is VARIADIC in clap (`-i, --image <FILE>...`), so the space form
# `-i file` greedily swallows the prompt positional that follows it — observed
# 2026-08-28: codex then reported "No prompt provided via stdin" and hung on
# stdin. The `--image=FILE` equals form binds exactly one value per occurrence,
# so repeat it once per file. Do not "simplify" this back to `-i "$img"`.
if [ "${#IMAGES[@]}" -gt 0 ]; then
  for img in "${IMAGES[@]}"; do ARGS+=("--image=$img"); done
fi
[ -n "$DIR" ] && ARGS+=(-C "$DIR")
# --json streams events to stdout, where the thread.started event carries the
# session ID; the final message still goes to the -o file. `resume <id>` must be
# the last thing before the prompt.
[ "$SESSION" = 1 ] && ARGS+=(--json)
[ -n "$RESUME" ] && ARGS+=(resume "$RESUME")

echo "codex-run: class=$CLASS model=$MODEL ($SOURCE) effort=$EFFORT service_tier=$SERVICE_TIER sandbox=$SANDBOX web=$WEB images=${#IMAGES[@]}" >&2
# </dev/null: with piped/absent stdin codex appends a <stdin> block and can hang
# OUT= must ALWAYS be the last line, even if something below fails. This script
# runs under `set -euo pipefail`, so any stray non-zero status after the codex
# call would otherwise abort before the path is printed and strand a completed
# result in a temp file the caller can no longer name. Observed 2026-09-15 on two
# --web runs: codex succeeded, the report was written, and OUT= never appeared.
EVENTS="" SESSION_ID=""
finish() {
  if [ -n "$EVENTS" ]; then rm -f -- "$EVENTS" 2>/dev/null || true; fi
  if [ -n "$SESSION_ID" ]; then printf 'SESSION=%s\n' "$SESSION_ID"; fi
  printf 'OUT=%s\n' "$OUT"
}
trap finish EXIT

# Unset every exported *_KEY / *_TOKEN variable for this call: an API key in the
# shell would switch codex from the ChatGPT plan to per-token API billing. Codex
# reads its own login from CODEX_HOME, so it needs none of them.
run_codex() {
  ( for v in $(compgen -e); do case "$v" in *_KEY|*_TOKEN) unset "$v" 2>/dev/null || : ;; esac; done
    exec codex "${ARGS[@]}" -- "$PROMPT" ) </dev/null
}
STATUS=0
if [ "$SESSION" = 1 ]; then
  EVENTS="$(mktemp "${TMPDIR:-/tmp}/codex-events.XXXXXX")" && [ -n "$EVENTS" ] || die "could not allocate Codex event file"
fi
: > "$OUT" || die "could not truncate OUT: $OUT"
if [ "$SESSION" = 1 ]; then
  run_codex >"$EVENTS" || STATUS=$?
  if [ "$STATUS" = 0 ]; then
    if ! RETURNED_ID="$(jq -ner 'first(inputs | select(.type == "thread.started")) | .thread_id | strings | select(length > 0)' "$EVENTS")" || [ -z "$RETURNED_ID" ]; then
      echo "codex-run: Codex did not return a session ID" >&2
      STATUS=1
    elif [ -n "$RESUME" ] && [ "$RETURNED_ID" != "$RESUME" ]; then
      echo "codex-run: Codex did not return the requested session ID" >&2
      STATUS=1
    else
      SESSION_ID="$RETURNED_ID"
    fi
  else
    jq -r 'select(.type == "error" or .type == "turn.failed") | .message // .error.message // empty' "$EVENTS" >&2 || true
  fi
else
  run_codex >&2 || STATUS=$?
fi
if [ "$STATUS" != 0 ]; then
  if [ ! -s "$OUT" ]; then
    printf 'codex-run: codex exited %s; the error is on stderr\n' "$STATUS" > "$OUT" || true
  fi
  exit 1
fi
exit 0
