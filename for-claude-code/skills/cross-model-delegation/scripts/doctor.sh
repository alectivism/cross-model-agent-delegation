#!/usr/bin/env bash
# doctor.sh — which wrappers will work here, and what to do about the others.
# It asks each CLI for its version and whether it is signed in. No model calls,
# and it opens no login file. Exit status: 0 when at least one other model can be
# reached, 1 when none can.
set -uo pipefail
case "${1:-}" in -h|--help) sed -n '2,6s/^# \{0,1\}//p' "$0"; exit 0 ;; esac

HERE="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")" && pwd)"
WORKS=0
ok()   { printf '  ok       %-14s %s\n' "$1" "$2"; }
bad()  { printf '  MISSING  %-14s %s\n' "$1" "$2"; }
note() { printf '           %-14s %s\n' "" "$1"; }
have() { command -v "$1" >/dev/null 2>&1; }
# Ask a CLI, for 30 seconds at most, without API keys: the wrappers use your subscription logins.
ask() {
  local limit=(); have perl && limit=(perl -e 'alarm 30; exec @ARGV or exit 127')
  env -u OPENAI_API_KEY -u CODEX_API_KEY -u GEMINI_API_KEY -u GOOGLE_API_KEY -u XAI_API_KEY -u GROK_API_KEY -u ANTHROPIC_API_KEY \
    ${limit[@]+"${limit[@]}"} "$@" </dev/null 2>&1
}
version() { ask "$1" --version | grep -oE '[0-9]+\.[0-9]+(\.[0-9]+)?' | head -1; }
at_least() { [ "$(printf '%s\n%s\n' "$2" "$1" | sort -t. -k1,1n -k2,2n -k3,3n | head -1)" = "$2" ]; }  # at_least <version> <minimum>

echo "Tools the wrappers need"
if have python3 && python3 -c 'import sys; sys.exit(sys.version_info < (3, 9))' 2>/dev/null; then ok python3 "$(python3 -c 'import platform; print(platform.python_version())')"
else bad python3 "needs 3.9 or newer; every wrapper reads results with it"; fi
if have jq; then ok jq "$(jq --version)"; else bad jq "codex-run.sh needs it. macOS: brew install jq. Linux: your package manager"; fi

echo "Codex (codex-run.sh, agent codex-runner)"
if ! have codex; then bad codex "npm install -g @openai/codex, then: codex login"
else
  state="$(ask codex login status)"
  case "$state" in
    *"Not logged in"*) bad codex "$(version codex) is installed but not signed in. Run: codex login" ;;
    *"Logged in"*)
      ok codex "$(version codex), $(printf '%s' "$state" | grep -m1 -o 'Logged in.*' | sed 's/ - .*//')"
      case "$state" in *"API key"*) note "signed in with an API key, so runs are billed per token. For your ChatGPT plan: codex logout, then codex login" ;; esac
      have jq && WORKS=1
      [ -r "${CODEX_HOME:-$HOME/.codex}/models_cache.json" ] || note "no model list yet, so built-in model names are used until you have started codex once" ;;
    *) bad codex "could not tell whether it is signed in: $(printf '%s' "$state" | tail -1 | cut -c1-100)" ;;
  esac
fi

echo "Gemini (agy-run.sh, agent agy-runner)"
if ! have agy; then bad agy "install it: https://antigravity.google/docs/cli/install . Then start agy once and sign in"
else
  models="$(ask agy models)"
  if printf '%s\n' "$models" | grep -q '^gemini-'; then
    ok agy "$(version agy), signed in"; WORKS=1
    for m in $(grep -oE 'gemini-[a-z0-9-]+' "$HERE/agy-run.sh" | sort -u); do
      printf '%s\n' "$models" | grep -q "^${m}[[:space:]]" || note "your plan or version doesn't list $m; a class that uses it needs --model"
    done
  else bad agy "$(version agy) is installed but lists no models. Start agy once and sign in"; fi
fi

echo "Grok (grok-run.sh, agent grok-runner)"
if ! have grok; then bad grok "install it: https://docs.x.ai/build/overview . Then run: grok login"
else
  models="$(ask grok models)"
  if printf '%s\n' "$models" | grep -q '(default)'; then
    ok grok "$(version grok), signed in"; WORKS=1
    note "live web search can still be missing: the research class says so when it is"
  else bad grok "$(version grok) is installed but lists no models. Run: grok login"; fi
fi

echo "Claude (alt-run.sh, agent claude-runner, the /jobs pane)"
if ! have claude; then bad claude "https://code.claude.com/docs/en/setup"
else
  v="$(version claude)"
  ok claude "$v"
  at_least "${v:-0}" 2.1.287 || note "the /jobs pane needs 2.1.287 or newer. Run: claude update"
  found=0
  for launcher in "$HOME"/.local/bin/claude-*; do
    [ -x "$launcher" ] || continue
    found=1 name="$(basename "$launcher")"
    if ask "$launcher" auth status | grep -q '"loggedIn": *true'; then ok "$name" "signed in"; WORKS=1; else bad "$name" "not signed in. Run: $name auth login"; fi
  done
  [ "$found" = 1 ] || note "no second Claude login. Optional: the claude-accounts skill sets one up"
fi

[ "$WORKS" = 1 ] && exit 0
echo "No other model can be reached yet. Install and sign in to at least one of the above."
exit 1
