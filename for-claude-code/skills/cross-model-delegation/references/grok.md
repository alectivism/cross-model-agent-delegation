# Grok via the Grok Build CLI (`grok`)

Grok Build is xAI's coding CLI. It runs on a SuperGrok subscription through a grok.com login that grok keeps in `~/.grok/auth.json`, so a call draws on the plan's weekly allowance instead of API billing. Everything here was verified on grok 1.0.100, the stable channel, on 2026-12-04 (session and resume re-checked 2026-12-06). `grok models` listed `grok-4.7` (the default; efforts low, medium, high, xhigh), `grok-4.7-build-fast` (faster, twice the usage), `grok-4.6` and `grok-4.5`.

## Setup

1. Install Grok Build from xAI, then run `grok login` once in a terminal and sign in with the account that holds the subscription.
2. Optional: to stop interactive grok from ever falling back to an API key, add `disable_api_key_auth = true` under `[auth]` in `~/.grok/config.toml`. `grok inspect` then shows `loginPolicy.apiKeyAuthDisabled: true`. The wrapper doesn't need it: it unsets every exported `*_KEY` and `*_TOKEN` variable, including `XAI_API_KEY`, for its own call.
3. `python3` runs the result parsing and the model picker. `timeout` (or Homebrew coreutils' `gtimeout`) on PATH enables the wrapper's time limit: without either, default runs have no limit, and an explicit `--timeout` is refused.

## Run it

```bash
scripts/grok-run.sh [--session | --resume <id>] [--model <id>] [--effort <e>] [--web] [-C <dir>] [-o <file>] <class> "<full-context prompt>"
```

Options go before the class.

| Class | Model / effort | Use for |
|---|---|---|
| `review` | newest grok / medium | fourth-family second opinion or approval vote on a draft, plan, argument or code (`--effort high` when a wrong verdict would be costly) |
| `prose` | newest grok / medium | critique of reader-facing prose; candidate wording as reference only |
| `research` | newest grok / medium, web and X search on | what is happening now, recency checks, what people on X are saying |
| `task` | newest grok / medium | multi-step read-only investigation of the files under `-C` |
| `fast` | newest grok / low | extraction, classification, mechanical reads |

"Newest grok" comes from `scripts/grok-models.py resolve`: the highest plain `grok-X.Y` in `grok models`, so a new release is used after the next refresh (within 24 hours) with no edit. Suffixed variants such as `grok-4.7-build-fast` are never picked automatically. The list is cached for 24 hours in `$XDG_CACHE_HOME/cross-model-delegation/grok-models.json` (`~/.cache` by default); `grok-models.py check` refreshes it now. If a refresh fails, the last pick is used (`STALE` on stderr), or `grok-4.7` with no cache (`FALLBACK`). `GROK_MODEL=<slug>` or `--model` overrides. The JSON usage report names the model `grok-4.7-build`: that is grok's server-side name for grok-4.7, not the build-fast variant.

Other options: `--effort low|medium|high|xhigh`, `--web` (web and X search in any class), `--timeout <sec>` (default 1800), `--max-turns <n>` (default 40). The last stdout line is `OUT=<file>`; read it. Exit 1 means the run failed and OUT says why (the stderr tail or a sign-in hint). A `max_tokens` or `refusal` stop also exits 1. Any other stop reason besides `end_turn`, such as a turn cap, exits 0 with a note in OUT to treat the answer as incomplete. Raw JSON is at `<OUT>.json`, stderr at `<OUT>.err`, and the prompt as sent at `<OUT>.prompt`.

### Follow-ups

Put `--session` before the class and capture `SESSION=<id>` (a UUID); later calls pass `--resume <id>` with only the new prompt. grok files sessions by working folder, so the wrapper gives each session its own folder under `$TMPDIR/grok-run-sessions-<uid>/<id>`, in a parent folder only your account can open. Resume works while that folder exists and `$TMPDIR` is the same; when the system clears temp files, the wrapper can no longer resume the session. grok's own session history is stored separately, under `~/.grok`.

## What every run can and cannot do

Every run is read-only by construction, so `-C` can point at the real folder (unlike agy, which writes inside its `-C`):

- **Tools:** Built-in tools are limited to `read_file`, `grep` and `list_dir` (`research` adds `web_fetch`; `--web` on another class turns on server-side search without `web_fetch`). No shell, no edits, no subagents, no image or video tools. `--tools` alone leaves the MCP meta-tools `search_tool` and `use_tool` in place (Grok's own review of the wrapper caught this), so the wrapper also passes `--disallowed-tools search_tool,use_tool` and denies `MCPTool(*)` as a second lock.
- **Sandbox:** `--sandbox read-only` (macOS Seatbelt) lets the process write only to `~/.grok` and temp folders. It limits writes, not reads: grok can read any file your account can read, and whatever it reads goes to xAI with the conversation. Because grok applies that profile itself, it cannot start inside another Seatbelt sandbox: under Codex's workspace sandbox it exits 1 with "could not apply the 'read-only' sandbox profile". Run it outside that sandbox, or with escalated permissions.
- **Working folder:** Always a fresh temp folder grok has never trusted. grok holds back global hooks, project rules and project MCP config in an untrusted folder, and the wrapper turns off Claude Code and Cursor compatibility scanning (`GROK_CLAUDE_*_ENABLED=0`, `GROK_CURSOR_*_ENABLED=0`), so your `CLAUDE.md` and Claude hooks don't load. `-C <dir>` becomes a line at the top of the prompt naming the folder, and grok reads it by absolute path. That line points grok at the folder; it is not a read boundary.
- **Search:** Web and X search are server-side tools, off (`--disable-web-search`) except in `research` or with `--web`.
- **Memory and updates:** `--no-memory` keeps delegated runs out of grok's cross-session memory. `--no-auto-update` and `GROK_DISABLE_AUTOUPDATER=1` keep a run from starting an update.
- **Sign-in:** A fake `open` and `xdg-open` on PATH stop a background run with a lapsed login from opening a browser tab; it fails and says so. Fix it by running `grok login` in a terminal.

Grok sees none of the calling conversation, no MCP servers and no skills. The prompt carries everything.

## Billing and quota

grok prefers a cached grok.com login over an API key once you are signed in, but before the first login it runs on `XAI_API_KEY` if one is exported. That is why the wrapper drops key variables: a lapsed login fails loudly instead of billing the API. Ignore the line `grok models` prints, "You are using XAI_API_KEY": it shows the key is present, not which login a turn uses.

The JSON result carries `total_cost_usd`, the API-equivalent price of the turn. A subscription login doesn't bill it; the wrapper prints it on stderr for scale only.

On 1.0.100, `grok usage` cannot report plan usage ("Run /usage inside grok instead"). Open grok interactively and type `/usage` to see the share of the week's allowance used and when it resets. The wrapper makes no plan-quota lookup and reads no credentials: it only checks that `~/.grok/auth.json` exists before a run.

## Test runs (2026-12-04, grok 1.0.100)

| Run | Time | Turns | Weekly allowance used |
|---|---|---|---|
| `--effort high review` with `-C` on this skill's `scripts/`, reviewing `grok-run.sh` against `agy-run.sh` | 16 min | 40 | about 1% (3.8M tokens, mostly cache reads; API-equivalent $0.84) |
| `--resume` of that session, one-sentence follow-up | 21 s | 1 | under 0.5% |
| `fast` with `-C` on `scripts/`, list the `.sh` files with a bash shebang | 13 s | 3 | under 0.5% (the answer matched `head -1` of every file) |
| `research`, latest stable grok version and date with sources | 77 s | 10 | about 1% (the versions it cited matched xAI's release channels) |

The high-effort review spent most of its 16 minutes checking the wrapper's flags against grok's bundled docs, and it found four real defects, all fixed, including the MCP meta-tool leak above. That depth is why `review` defaults to medium: use `--effort high` for a consequential verdict and expect 10 to 20 minutes when it has a folder to read. Run long jobs in the background.

## Version watch

xAI's unified Grok Build 2.x (2.0.9 on 2026-12-03) runs on a background daemon, where tool names and `grok usage` behave differently from 1.0.x. The tool restrictions above were verified on 1.0.x only. If `grok --version` shows 2.x, rerun the four test runs above before trusting the wrapper.

## Choosing Grok

- **Approval votes:** Add `grok-run.sh review` beside a Claude run and a Codex `review` (and agy for writing) when you want approval from more model families or the stakes are high. Treat disagreement as the finding.
- **Spreading load:** When Claude, Codex or the agy Gemini pool is near its limit, Grok can take reviews, critiques and investigations. It is read-only, so implementation stays with Codex `implement` or Claude.
- **Live research:** `research` searches the web and X server-side. Use it for what changed this week, product launches, and what practitioners are saying.
- **Writing:** Treat `prose` output as critique or candidate wording; keep the final text with your main model.

## What grok's Claude Code import does outside the wrapper

On first launch grok imports Claude Code settings: MCP servers into `~/.grok/config.toml` (as `${VAR}` references, not values), Claude's allow and deny rules, `~/.claude/skills` as a skill folder, and Claude's hooks into `~/.grok/hooks/imported-from-claude.json`. In a folder you trust, interactive grok runs those hooks, and it matches hook matchers against both its own tool names and Claude's, so a `Bash` matcher fires on grok's shell tool. Hooks that edit Claude Code's own state (`~/.claude.json`, for example) then run on every grok session start and end. Review that file and keep only the guards you want; running `/import-claude` in grok brings the rest back. The wrapper runs none of these hooks, because it works in an untrusted temp folder.
