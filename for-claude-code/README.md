# Cross-Model Delegation for Claude Code

Claude Code keeps planning and synthesis on your main model and hands worker tasks to other model families: the OpenAI Codex CLI (GPT-6 Astra, Sol and Luna) for code, review and reasoning, Gemini 4 Neon, Carbon and Hydrogen through Google's Antigravity CLI for writing, a third opinion, the hardest reasoning and images, and Grok through xAI's Grok Build CLI for a fourth opinion and live web and X research. Shell wrappers own the command-line flags, so Claude picks a task class (seven for Codex: `commit`, `implement`, `explore`, `ingest`, `review`, `hardest`, `prose`; six for Gemini, five for Grok) instead of improvising model, effort or sandbox settings. The plugin also runs a second Claude login side by side with one shared configuration, lets Claude compact and switch logins itself under cmux, and ships model-pinned agent templates so ad-hoc subagents stop inheriting an expensive session model.

Full documentation, model prices and the evidence behind the routing: [github.com/alectivism/cross-model-agent-delegation](https://github.com/alectivism/cross-model-agent-delegation).

## Install

```
/plugin marketplace add alectivism/cross-model-agent-delegation
/plugin install cross-model-delegation@cross-model-agent-delegation
```

## What's inside

- **`skills/cross-model-delegation`**: `codex-run.sh` (Codex wrapper), `codex-models.sh` (resolves Codex model tiers from the CLI's own catalog), `codex-guard.sh` (optional hook that blocks raw `codex exec`), `agy-run.sh` (Gemini wrapper), `grok-run.sh` (Grok wrapper), `grok-models.py` (picks the newest Grok model from grok's own list), and the skill instructions.
- **`skills/claude-accounts`**: `setup.sh`, the `claude-alt.sh` launcher, `alt-run.sh`, `accounts.py` (usage for a statusline) and `sync_config.py`.
- **`skills/session-control`**: `session_ctl.py` (types `/compact`, `/exit` plus resume, or `/mcp enable` into the session's own cmux pane) and `ctx-hint.py` (a hook that flags when context passes 250k).
- **`agents/`**: nine Claude subagent templates with `model:` and `effort:` pinned, plus a blank `_template.md`.

## Requirements

Claude Code. For Codex delegation, the Codex CLI signed in to a ChatGPT plan. For Gemini, the Antigravity CLI (`agy`) signed in to a Google AI Pro or Ultra plan. For Grok, the Grok Build CLI (`grok`) signed in to a SuperGrok plan. `python3` for the wrappers and account scripts. `jq` for Codex tier resolution (without it the wrapper falls back to pinned model names), Codex follow-up sessions and the optional guard hook. Optional: `timeout` or `gtimeout` to enforce `grok-run.sh --timeout`.

## What it runs, sends and writes

Nothing runs on install: the plugin has no hooks or MCP servers. Scripts run only when Claude or you invoke them.

- **`codex-run.sh`** runs your installed `codex` CLI with your prompt. The prompt, any `--img` images, any `--schema` file and the files Codex reads in its working folder go to OpenAI under your own Codex login; `--web` adds web search. `implement` and `--write` let Codex edit files in that folder. It unsets every exported `*_KEY` and `*_TOKEN` variable for that call, so an API key in your shell can't switch the run from your ChatGPT plan to API billing (a Codex login made with `codex login --with-api-key` still bills that key). The answer is written to a temp file whose path it prints. With `--session` or `--resume` it also writes Codex's JSON event stream to a temp file, reads the session ID from it with `jq`, and deletes it.
  `--apps <a,b>` turns on only the read-only tools of the named ChatGPT connectors (every other connector, plugin, computer-use and browser feature stays off, and the run stops with exit 3 if `codex features list` can't confirm that); `--list-apps` lists the connectors in Codex's local cache.
- **`codex-models.sh`** reads `$CODEX_HOME/models_cache.json`, which the Codex CLI maintains. Its `sync-agents` command rewrites the `model =` line in your `~/.codex/agents/*.toml` files, writing each through a temporary file in that folder.
- **`agy-run.sh`** runs your installed `agy` CLI with your prompt, which goes to Google under your own Google login with any files agy reads. It unsets every exported `*_KEY` and `*_TOKEN` variable for that call, starts agy in a new empty temp folder (or the folder you pass with `-C`, where agy can write), and writes the answer to a temp file plus agy's raw JSON (`<OUT>.json`) and stderr (`<OUT>.err`) beside it, readable only by you. Antigravity keeps its own conversation history, which `--resume` continues.
- **`grok-run.sh`** runs your installed `grok` CLI with your prompt, which goes to xAI under your own grok.com login, with the absolute `-C` path and any files grok reads. Its tools are read-only, but it can read any file your account can read, and `research` (or `--web`) adds server-side web and X search, with `research` also fetching URLs. It checks that `~/.grok/auth.json` exists without reading it, unsets every exported `*_KEY` and `*_TOKEN` variable for the call, starts grok in a new temp folder (one per session under `$TMPDIR/grok-run-sessions-<uid>/`, a folder only you can open) with grok's read-only sandbox, turns off grok's Claude Code and Cursor imports for the run, puts a fake `open` on PATH so a lapsed login can't open a browser tab, and writes the prompt, raw JSON, stderr and answer to files readable only by you.
- **`grok-models.py`** runs `grok models` (no model turn), without key variables and with the same browser guard, and caches the model list in `$XDG_CACHE_HOME/cross-model-delegation/grok-models.json` (`~/.cache` by default).
- **`codex-guard.sh`** reads the hook's JSON input and prints a deny decision for raw `codex exec` commands. It sends nothing. It is active only if you add it to your `settings.json` yourself, pointing at its path inside the plugin's install folder.
- **`setup.sh <name>`** creates `~/.claude-<name>/` with symlinks back into `~/.claude`, and links a `claude-<name>` launcher into `~/.local/bin`.
- **`claude-alt.sh`** runs `sync_config.py`, then unsets any exported Anthropic key or token variable (so the second login can't run on an API key), then starts the `claude` CLI with `CLAUDE_CONFIG_DIR` set to the second config folder.
- **`sync_config.py`** copies MCP server and per-project settings from `~/.claude.json` into the second login's `.claude.json`. Login and account fields are never copied. MCP server definitions are copied as they are, so a key or header written literally into one is copied too.
- **`alt-run.sh`** runs one headless `claude -p` task under the second login and writes the result to a temp file, with the raw JSON (`<OUT>.json`) and stderr (`<OUT>.err`) beside it.
- **`session_ctl.py`** reads the session's own transcript for its token count and runs `cmux read-screen`, `cmux send` and `cmux send-key` against the current pane. It types only the requested action (`/compact` with optional focus text, `/exit`, the shell-quoted resume command, an optional `--continue` message, or `/mcp`) and logs to `~/.claude/state/session-ctl.log`.
- **`ctx-hint.py`** reads the transcript path from the hook input and prints one line when context passes the threshold. It is active only if you add it to your `settings.json`.
- **`accounts.py`** reads the `rate_limits` object Claude Code passes to the statusline on stdin and caches each login's 5h and weekly usage in `~/.claude/claude-accounts-usage.json`. It reads no credentials and makes no network calls.

Only the wrappers that run a model (`codex-run.sh`, `agy-run.sh`, `grok-run.sh`, `alt-run.sh`) and `grok-models.py`, which asks grok for its model list, send anything off your machine, each through the CLI you installed and signed in to. No script reads your provider login credentials or collects telemetry. Every wrapper's `-o` writes wherever you point it.

## Privacy

The plugin collects no data, sends no telemetry and runs no server of its own. A prompt you delegate goes to OpenAI, Google, xAI or Anthropic through the CLI you installed and signed in to, under that provider's own terms and privacy policy. Usage numbers and output files stay on your machine.

## License

MIT, as set in `plugin.json` and the repository's `LICENSE`.
