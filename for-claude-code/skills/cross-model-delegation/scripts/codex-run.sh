#!/usr/bin/env bash
# codex-run.sh — deterministic wrapper for driving Codex CLI as a subagent.
# The caller classifies the task; this script owns model, effort, sandbox,
# MCP suppression, auth hygiene, and output handling. Never hand-roll flags.
#
# Usage:
#   codex-run.sh <task-class> [options] [--] "<full-context prompt>"
#
# Models are NOT pinned here. Each class maps to a TIER, and codex-models.sh
# resolves the tier by model FAMILY against Codex's live catalog
# ($CODEX_HOME/models_cache.json, refreshed on every codex run), newest
# generation first, so a new release is picked up automatically:
#   frontier  newest Astra  (2026-12-30: gpt-6.3-astra)  strongest; 4x Sol's usage per token
#   standard  newest Sol    (2026-12-30: gpt-6.2-sol)    everyday workhorse
#   fast      newest Luna   (2026-12-30: gpt-6-luna)     cheap leaf MODEL. A model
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
#   --priority      request the PRIORITY ("Fast") service tier: quicker answers for
#                   more of your plan. Uses 2x the included usage on GPT-6.3 Astra
#                   and GPT-6.2 Astra/Sol, 2.5x on older models (OpenAI's Codex
#                   pricing page, 2026-12-30). Unrelated to the `fast` MODEL tier.
#   --standard      the normal service tier. This is the default; the flag is for
#                   one call when CODEX_PRIORITY=1 is set.
#   --write         force workspace-write sandbox
#   --verbosity <v> low|medium|high: length of the answer (default: the model's own)
#   --web           enable live built-in web search
#   --apps <a,b>    enable only these ChatGPT connectors and their read-only tools
#                   match by connector name, namespace or ID (requires jq)
#   --list-apps     list connectors and read-only tool counts from Codex's local
#                   cache as of the last Codex session with apps on (requires jq)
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
# Environment, all optional:
#   CODEX_PRIORITY=1     use the priority service tier unless a call says --standard
#   CODEX_QUOTA_GATE=1   ask quota.py first: when the Codex week is on pace to run out
#                        (TIGHT) or nearly gone (CLOSED), send nothing and exit 3
#   CODEX_ALLOW_TIGHT=1  run this call anyway
#   CODEX_FRONTIER_FAMILY, CODEX_STANDARD_FAMILY, CODEX_FAST_FAMILY, CODEX_MODEL
#                        change what the tiers resolve to (see codex-models.sh)
#
# Read-only runs work in any folder. A run that can write needs a git repository
# (Codex's own rule), because git is how you undo its edits.
#
# Headless by default (verified 2026-12-30 on codex-cli 0.180.0).
# --ignore-user-config drops configured MCP servers and plugins, but apps,
# bundled plugin servers, computer/browser use and web search need explicit
# disables. --web and --apps opt in to web search and named connectors only.
# If codex features list cannot confirm the requested feature states, exit 3
# before sending the prompt.
#
# Prints the output file path on the last line as OUT=<path> (after SESSION=<id>
# when asked). Read that file; NEVER pipe codex stdout through head/tail (silent
# truncation, 2026-07-14). Exit codes:
#   0  success
#   1  Codex run failed
#   2  usage or local setup error
#   3  nothing was sent: Codex could not be confirmed headless, or the quota gate said no

set -euo pipefail
case "${1:-}" in -h|--help) sed -n '2,/^set /{/^set /d;s/^# \{0,1\}//;p;}' "${BASH_SOURCE[0]}"; exit 0 ;; esac

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
MODELS="$HERE/codex-models.sh"

die() { echo "codex-run: $*" >&2; exit 2; }

die3() {
  printf 'codex-run: HEADLESS CHECK FAILED: %s\n' "$*" >&2
  if [ -n "${FEATURE_ERRORS:-}" ]; then printf '%s\n' "$FEATURE_ERRORS" >&2; fi
  echo "codex-run: nothing was sent to Codex." >&2
  exit 3
}

# Unset every exported *_KEY / *_TOKEN variable so that an API key in the shell
# cannot switch Codex from the ChatGPT plan to API billing.
no_keys() {
  ( for v in $(compgen -e); do case "$v" in *_KEY|*_TOKEN) unset "$v" 2>/dev/null || : ;; esac; done
    exec "$@" ) </dev/null
}

# The feature checks need no model, but the npm launcher starts Node for each one.
# When a native binary of the same package sits behind it, use that: about 0.1 s
# instead of seconds. cmux puts its own `codex` shim first on PATH; look past it.
probe_bin() {
  local found real native
  found="$(PATH="$(printf '%s' "$PATH" | tr ':' '\n' | grep -v 'cmux-cli-shims' | paste -sd: -)" command -v codex || true)"
  [ -n "$found" ] || { echo codex; return 0; }
  real="$(readlink -f "$found" 2>/dev/null || echo "$found")"
  case "$real" in
    *.js) for native in "$(dirname "$real")"/../node_modules/@openai/codex-*/vendor/*/bin/codex \
                        "$(dirname "$real")"/../../codex-*/vendor/*/bin/codex; do
            if [ -x "$native" ]; then echo "$native"; return 0; fi
          done ;;
  esac
  echo "$found"
}

CODEX_HOME_DIR="${CODEX_HOME:-$HOME/.codex}"
# Newest Codex apps tool cache: one entry per connector tool, with annotations.
apps_cache() {
  local f
  while IFS= read -r f; do
    jq -e '(.tools | length) > 0' "$f" >/dev/null 2>&1 && { echo "$f"; return 0; }
  done < <(ls -t "$CODEX_HOME_DIR"/cache/codex_apps_tools/*.json 2>/dev/null)
  return 1
}
if [ "${1:-}" = "--list-apps" ]; then
  command -v jq >/dev/null || die "jq is required for --list-apps"
  CACHE="$(apps_cache)" || die "no Codex apps cache under $CODEX_HOME_DIR/cache/codex_apps_tools (run any Codex session with apps on once)"
  printf '%s\n' "Connectors from Codex's local cache (as of the last Codex session with apps on)"
  jq -r '.tools | group_by(.connector_id // "")[] | [ (.[0].tool_namespace // "" | sub("^codex_apps__"; "")), (.[0].connector_name // ""), (.[0].connector_id // ""), (map(select(.tool.annotations.readOnlyHint == true and .tool.annotations.destructiveHint != true)) | length), length ] | @tsv' "$CACHE" \
    | sort -f | awk -F'\t' 'BEGIN { printf "%-28s %-28s %-48s %s\n", "NAME", "CONNECTOR", "ID", "READ-ONLY/ALL" } { printf "%-28s %-28s %-48s %s/%s\n", $1, $2, $3, $4, $5 }'
  exit 0
fi

usage() {
  die "usage: codex-run.sh <commit|implement|explore|ingest|review|hardest|prose> [--escalate] [--effort E] [--model SLUG] [--priority | --standard] [--verbosity V] [--ctx-mgmt] [--write] [--web] [--apps a,b] [-C dir] [-o file] [--schema file] [--img file]... [--session | --resume id] [--] \"<prompt>\""
}
[ $# -ge 2 ] || usage

CLASS="$1"; shift
[ "${CODEX_PRIORITY:-0}" = 1 ] && PRIORITY=1 || PRIORITY=0
ESCALATE=0 WRITE=0 WEB=0 APPS="" CTX_MGMT=0 VERBOSITY="" DIR="" OUT="" EFFORT_OVERRIDE="" MODEL_OVERRIDE="" SCHEMA=""
IMAGES=()
SESSION=0 RESUME=""
END_OPTIONS=0
while [ $# -gt 0 ]; do
  case "$1" in
    --)          END_OPTIONS=1; shift; break ;;
    --escalate)  ESCALATE=1; shift ;;
    --effort)    [ $# -ge 3 ] || die "--effort needs a value and a prompt"
                 EFFORT_OVERRIDE="$2"; shift 2 ;;
    --model)     [ $# -ge 3 ] || die "--model needs a value and a prompt"
                 MODEL_OVERRIDE="$2"; shift 2 ;;
    --priority)  PRIORITY=1; shift ;;
    --standard)  PRIORITY=0; shift ;;
    --fast-tier) PRIORITY=1
                 echo "codex-run: --fast-tier is now --priority (it selects the PRIORITY SERVICE TIER, not the fast/luna model tier)" >&2
                 shift ;;
    --verbosity) [ $# -ge 3 ] || die "--verbosity needs a value and a prompt"
                 case "$2" in low|medium|high) VERBOSITY="$2" ;;
                   *) die "invalid --verbosity: $2 (low|medium|high)" ;; esac
                 shift 2 ;;
    --ctx-mgmt)  CTX_MGMT=1; shift ;;
    --write)     WRITE=1; shift ;;
    --web)       WEB=1; shift ;;
    --apps)      [ $# -ge 3 ] || die "--apps needs a value and a prompt"
                 [[ "$2" =~ ^[A-Za-z0-9_.,\ -]+$ ]] || die "--apps takes comma-separated connector names (got: $2)"
                 [ -n "${2//[ ,]/}" ] || die "--apps got no connector names"
                 APPS="$2"; shift 2 ;;
    -C)          [ $# -ge 3 ] || die "-C needs a value and a prompt"
                 DIR="$2"; shift 2 ;;
    -o)          [ $# -ge 3 ] || die "-o needs a value and a prompt"
                 OUT="$2"; shift 2 ;;
    --schema)    [ $# -ge 3 ] || die "--schema needs a value and a prompt"
                 SCHEMA="$2"; shift 2 ;;
    --img)       [ $# -ge 3 ] || die "--img needs a value and a prompt"
                 [ -f "$2" ] || die "--img file not found: $2"; IMAGES+=("$2"); shift 2 ;;
    --session)   SESSION=1; shift ;;
    --resume)    [ $# -ge 3 ] || die "--resume needs a value and a prompt"
                 RESUME="$2"
                 [[ "$RESUME" =~ ^[[:xdigit:]]{8}-[[:xdigit:]]{4}-[[:xdigit:]]{4}-[[:xdigit:]]{4}-[[:xdigit:]]{12}$ ]] || die "--resume needs a Codex session UUID"
                 SESSION=1; shift 2 ;;
    *)           break ;;
  esac
done
PROMPT="${1:-}"
[ $# -eq 1 ] && [ -n "$PROMPT" ] || usage
if [ "$END_OPTIONS" = 0 ] && [[ "$PROMPT" == --* ]]; then usage; fi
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

if [ "${CODEX_QUOTA_GATE:-0}" = 1 ] && [ "${CODEX_ALLOW_TIGHT:-0}" != 1 ]; then
  GATE="$(python3 "$HERE/quota.py" state codex 2>/dev/null || true)"
  case "$GATE" in
    TIGHT*|CLOSED*)
      echo "codex-run: nothing was sent, because Codex is ${GATE}: use another model for this one, or set CODEX_ALLOW_TIGHT=1 to run it anyway." >&2
      exit 3 ;;
  esac
fi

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
SERVICE_TIER="default"
if [ "$PRIORITY" = 1 ]; then
  SERVICE_TIER="priority"
  # Rarely worth it for background work, so it has to be asked for.
  echo "codex-run: WARNING the priority service tier uses 2x to 2.5x of your plan's usage, depending on the model" >&2
fi

# --strict-config makes codex REJECT unknown -c keys instead of ignoring them.
# Added 2026-09-16 and it immediately caught `preferred_auth_method`, which was
# removed from codex somewhere before 0.153.4 (0 occurrences in the binary) and
# had been silently dropped on every call since. Dropping key variables below
# is what actually forces subscription auth, so nothing was broken by its loss --
# but nothing would have told us either. Keep --strict-config: a key that gets
# renamed upstream should fail loudly, not quietly un-pin effort or service_tier.
#
# --ignore-user-config drops user-configured MCP servers and plugins.
# -c 'mcp_servers={}' is a no-op: TOML table overrides MERGE, verified via
# `codex mcp list` 2026-07-15.
# Auth still resolves via CODEX_HOME. Everything config.toml provided (model,
# effort, sandbox, service_tier) is re-pinned explicitly below. service_tier is
# pinned because the catalog can carry a default_service_tier of its own: until
# late 2026 it said "priority" for every model, which spends 2x the usage.
# approval_policy: nobody is there to approve anything. "never" means a command the
# sandbox blocks simply fails. Since 0.180.0 exec's own default sends such a command
# to an automatic reviewer in write runs, which can let it out of the sandbox.
# multi_agent_v2 flags: v2-parent models (astra, sol, terra per the catalog's
# multi_agent_version) get "collab" spawn tools that HIDE model/reasoning_effort
# by default (openai/codex#31814); these restore them so an orchestrator can
# route leaves. Verified on sol 2026-07-16.
# Under cmux: no computer-use MCP injection on the probes or the run, and no session
# hooks (they file a delegated run under the tab of the chat that started it, and rename it).
export CMUX_COMPUTER_USE_MCP_DISABLED=1 CMUX_CODEX_HOOKS_DISABLED=1
HEADLESS=()
WANT_APPS_STATE=false
if [ -z "$APPS" ]; then
  HEADLESS+=(--disable apps)
else
  HEADLESS+=(--enable apps)
  WANT_APPS_STATE=true
fi
WEB_SEARCH=disabled
if [ "$WEB" = 1 ]; then
  WEB_SEARCH=live
fi
HEADLESS+=(-c "web_search=\"$WEB_SEARCH\"")
APP_IDS=""
if [ -n "$APPS" ]; then
  command -v jq >/dev/null || die "jq is required for --apps"
  CACHE="$(apps_cache)" || die "--apps needs the Codex apps cache ($CODEX_HOME_DIR/cache/codex_apps_tools); none found"
  # Everything off unless named; destructive and open-world tools off by default.
  HEADLESS+=(-c 'apps._default.enabled=false' -c 'apps._default.destructive_enabled=false' -c 'apps._default.open_world_enabled=false')
  IFS=',' read -r -a WANT_APPS <<<"$APPS"
  for want in "${WANT_APPS[@]}"; do
    want="$(printf '%s' "$want" | tr -d ' ')"; [ -n "$want" ] || continue
    key="$(printf '%s' "$want" | LC_ALL=C tr '[:upper:]' '[:lower:]' | LC_ALL=C tr -cd 'a-z0-9')"
    [ -n "$key" ] || die "--apps: invalid connector name '$want'"
    ids="$(jq -r --arg w "$want" --arg k "$key" '[.tools[] | (.connector_id // "") as $id
        | select($id != "" and ($id == $w
          or (((.tool_namespace // "") | sub("^codex_apps__"; "") | ascii_downcase | gsub("[^a-z0-9]"; "")) == $k)
          or (((.connector_name // "") | ascii_downcase | gsub("[^a-z0-9]"; "")) == $k))) | $id] | unique | .[]' "$CACHE")" || die "--apps: could not read the apps cache $CACHE"
    [ -n "$ids" ] || die "--apps: no connector matches '$want' (see codex-run.sh --list-apps)"
    [[ "$ids" != *$'\n'* ]] || die "--apps: '$want' matches more than one connector: ${ids//$'\n'/ }"
    id="$ids"
    [[ "$id" =~ ^(connector|asdk_app)_[A-Za-z0-9_]+$ ]] || die "--apps: unexpected connector id '$id'"
    # Read-only: the app is on, its tools default to off, and only tools the
    # connector annotates readOnlyHint=true are switched back on.
    HEADLESS+=(-c "apps.$id.enabled=true" -c "apps.$id.default_tools_enabled=false"
               -c "apps.$id.destructive_enabled=false" -c "apps.$id.open_world_enabled=true")
    TOOLS_RO="$(jq -r --arg id "$id" '.tools[] | select((.connector_id // "") == $id and .tool.annotations.readOnlyHint == true and .tool.annotations.destructiveHint != true) | (.tool.name // "") | sub("^[^.]*\\."; "")' "$CACHE")" \
      || die "--apps: could not read $want's tools from $CACHE"
    n=0
    while IFS= read -r tool; do
      [[ "$tool" =~ ^[A-Za-z0-9_-]+$ ]] || continue
      HEADLESS+=(-c "apps.$id.tools.\"$tool\".enabled=true"); n=$((n + 1))
    done <<<"$TOOLS_RO"
    [ "$n" -gt 0 ] || die "--apps: '$want' has no read-only tools, so nothing would be turned on"
    APP_IDS="${APP_IDS:+$APP_IDS,}$want=$id($n read-only tools)"
  done
fi
# features list accepts the shared overrides. exec also uses --strict-config
# and --ignore-user-config, which are specific to the execution command.
probe_features() {
  local errors status=0
  errors="$(mktemp "${TMPDIR:-/tmp}/codex-features.XXXXXX")" || die3 "could not allocate feature probe output"
  FEATURES="$(no_keys "$PROBE_BIN" features list "$@" 2>"$errors")" || status=$?
  FEATURE_ERRORS="$(<"$errors")"
  rm -f -- "$errors"
  return "$status"
}
command -v codex >/dev/null || die "codex is not installed: npm install -g @openai/codex, then codex login"
PROBE_BIN="$(probe_bin)"
probe_features || die3 "could not run codex features list"
for f in apps plugins; do
  awk -v f="$f" '$1 == f { found=1 } END { exit !found }' <<<"$FEATURES" \
    || die3 "this Codex does not list the '$f' feature"
done
DISABLED=()
while IFS= read -r f; do
  HEADLESS+=(--disable "$f")
  DISABLED+=("$f")
done < <(awk '$1 ~ /(plugin|computer|browser)/ { print $1 }' <<<"$FEATURES")
probe_features "${HEADLESS[@]}" || die3 "Codex rejected the headless flags"
state() { awk -v f="$1" '$1 == f { print $NF }' <<<"$FEATURES"; }
[ "$(state apps)" = "$WANT_APPS_STATE" ] || die3 "apps feature reads '$(state apps)', expected $WANT_APPS_STATE"
for f in "${DISABLED[@]}"; do
  [ "$(state "$f")" = false ] || die3 "$f feature reads '$(state "$f")', expected false"
done
while IFS= read -r f; do
  die3 "$f feature reads 'true', expected false"
done < <(awk '$1 ~ /(plugin|computer|browser)/ && $NF == "true" { print $1 }' <<<"$FEATURES")
echo "codex-run: headless check passed (apps=$WANT_APPS_STATE, confirmed off: ${DISABLED[*]}; web search $WEB_SEARCH by config)" >&2

if [ -z "$OUT" ]; then
  OUT="$(mktemp "${TMPDIR:-/tmp}/codex-run.XXXXXX")" && [ -n "$OUT" ] || die "could not allocate OUT"
fi
ARGS=(exec --ignore-user-config --strict-config -m "$MODEL"
  -c "model_reasoning_effort=\"$EFFORT\""
  -c 'approval_policy="never"'
  -c "service_tier=\"$SERVICE_TIER\""
  -c 'features.multi_agent_v2.hide_spawn_agent_metadata=false'
  -c 'features.multi_agent_v2.tool_namespace="agents"'
  -s "$SANDBOX"
  -o "$OUT")
ARGS+=("${HEADLESS[@]}")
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
# Codex won't start outside a git repository. A read-only run can't change anything,
# so it may; a run that can write keeps the check.
[ "$SANDBOX" = read-only ] && ARGS+=(--skip-git-repo-check)
# --json streams events to stdout, where the thread.started event carries the
# session ID; the final message still goes to the -o file. `resume <id>` must be
# the last thing before the prompt.
[ "$SESSION" = 1 ] && ARGS+=(--json)
[ -n "$RESUME" ] && ARGS+=(resume "$RESUME")

echo "codex-run: class=$CLASS model=$MODEL ($SOURCE) effort=$EFFORT service_tier=$SERVICE_TIER sandbox=$SANDBOX web=$WEB apps=${APP_IDS:-none} images=${#IMAGES[@]}" >&2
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

run_codex() { no_keys codex "${ARGS[@]}" -- "$PROMPT"; }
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
if [ "${CODEX_QUOTA_GATE:-0}" = 1 ]; then  # this call moved the meter: refresh it for the next one
  ( python3 "$HERE/quota.py" refresh codex >/dev/null 2>&1 </dev/null & ) || true
fi
if [ "$STATUS" != 0 ]; then
  if [ ! -s "$OUT" ]; then
    printf 'codex-run: codex exited %s; the error is on stderr\n' "$STATUS" > "$OUT" || true
  fi
  exit 1
fi
exit 0
