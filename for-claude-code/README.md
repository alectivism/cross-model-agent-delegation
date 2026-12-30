# Cross-Model Delegation for Claude Code

Claude Code keeps the plan and the final word, and hands tasks to other models: Codex (GPT) for code and code review, Gemini for plans, prose and images, Grok for one more opinion and live web and X research. Each goes through the command line tool and the subscription you already have. You say "ask Codex to review this". Claude picks a task class, and a script picks the model, effort and permissions.

The plugin also runs a second Claude login beside your first, and lets Claude compact its own session or move it to the other login.

Model prices, benchmark costs and the evidence behind the choices are in the [repository README](https://github.com/alectivism/cross-model-agent-delegation#delegation-models-prices-and-when-it-pays).

## Install

```bash
claude plugin install cross-model-delegation --marketplace alectivism/cross-model-agent-delegation
```

That form needs Claude Code 2.1.275 or later; inside a session, type `/plugin install cross-model-delegation --marketplace alectivism/cross-model-agent-delegation`. Start a new session, then ask Claude to "run the delegation doctor". It says which tools are installed and signed in, and what to do about the rest.

In Codex, the same wrappers run from `codex plugin marketplace add alectivism/cross-model-agent-delegation && codex plugin add cross-model-delegation@cross-model-agent-delegation`. Without the plugin system, copy a skill folder into `~/.claude/skills/` (and the agent files into `~/.claude/agents/`), or run `npx skills add alectivism/cross-model-agent-delegation --skill cross-model-delegation`, which copies the skill only: no `/jobs` pane and no agents.

## What you need

| For | You need |
|---|---|
| everything | Claude Code, `python3` 3.9 or newer, macOS or Linux |
| Codex | the [Codex CLI](https://github.com/openai/codex) signed in to a ChatGPT plan, and `jq` |
| Gemini | the [Antigravity CLI](https://antigravity.google/docs/cli/install) (`agy`) signed in to a Google AI Pro or Ultra plan |
| Grok | [Grok Build](https://docs.x.ai/build/overview) (`grok`) signed in to a SuperGrok plan. `timeout` or `gtimeout` for its time limit |
| the `/jobs` pane | Claude Code 2.1.287 or newer |
| `session-control` | [cmux](https://github.com/manaflow-ai/cmux) on macOS |

One of Codex, Gemini or Grok is enough.

## What's inside

- **`skills/cross-model-delegation`**: the three wrappers `codex-run.sh`, `agy-run.sh` and `grok-run.sh`, `doctor.sh`, `delegated-jobs.py` (start, wait for and list runs), `quota.py` (how much of each plan is left), `codex-models.sh` and `grok-models.py` (find the newest models), and `codex-guard.sh` (an optional hook).
- **`skills/claude-accounts`**: a second Claude login that shares your settings: `setup.sh`, `alt-run.sh` (run one task on it), `accounts.py` (usage of both) and two helpers.
- **`skills/session-control`**: `session_ctl.py` types `/compact`, a login switch or `/mcp` into Claude's own cmux pane, and `ctx-hint.py` is an optional hook that says when to compact.
- **`agents/`**: four runners (`codex-runner`, `agy-runner`, `grok-runner`, `claude-runner`) that show a delegated run as a subagent you can open, and nine subagent templates with their model and effort set.
- **`/jobs`**: a side pane with every delegated run: model, time, latest step, and a button that opens the answer. `/jobs off` closes it.

## What it runs, sends, and writes

**By itself, the plugin does one thing:** its hooks file loads the `/jobs` pane, which adds that command when a session starts. The pane runs `delegated-jobs.py list` every 4 seconds while it is open and showing, and nothing otherwise. Set `DELEGATED_JOBS_PANE=auto` to open it in every session. There are no other active hooks and no MCP servers. Everything below runs only when Claude or you start it.

**Sent to another company, through the tool you installed and signed in to:**

- **`codex-run.sh`** sends your prompt, attached pictures or schema, and the files Codex reads to OpenAI. `implement` and `--write` let Codex edit files in the folder you give it. MCP servers, plugins, connectors and web search are off unless the call turns them on, and it sends nothing when it can't confirm that. `--apps` turns on only the read-only tools of the ChatGPT connectors you name.
- **`agy-run.sh`** sends your prompt and the files agy reads to Google. Without `-C` it works in an empty temp folder with no shell. With `-C` it can run commands and edit files in that folder, and not outside it. For the length of the run it writes one small agent file to a temp folder.
- **`grok-run.sh`** sends your prompt and the files Grok reads to xAI. It can't write or run commands, but it can read any file your account can. `research` and `--web` add web and X search and page fetching.
- **`alt-run.sh`** runs one `claude -p` task on your second Claude login, with your own settings and permissions, and stops at $20 of API-price usage unless you change that. It takes the calling session's identity out first, so the run can't act as that session. Claude Code refuses to resume a session another account started; `--allow-account-switch` allows it and sends the whole conversation to the second account.

All four remove API keys or session details from the environment of the run. The first three remove every exported variable that ends in `_KEY` or `_TOKEN`, so a run uses your plan and not API billing. Answers go to files only you can read, in your temp folder or where `-o` says, with the raw result beside them.

**Only on your computer, no model call:**

- **`delegated-jobs.py`** starts a wrapper in the background and keeps a folder for each run in `~/.claude/delegated-jobs`: the class, the first words of the prompt, what the wrapper printed, its exit code and the answer, readable only by you. Nothing deletes these, so remove old ones when you like. `list` also looks through the process list for wrappers started by hand.
- **`quota.py`** asks `codex app-server` and `agy usage` how much of each plan is left, reads the file `accounts.py` keeps, and stores the numbers in `~/.cache/cross-model-delegation`. It is a hook only if you add it.
- **`doctor.sh`** runs `--version` and each tool's own sign-in check (`codex login status`, `agy models`, `grok models`, `claude-<name> auth status`). It writes nothing.
- **`codex-models.sh`** reads the model list Codex keeps in `~/.codex`. Its `sync-agents` command rewrites the `model =` line in your `~/.codex/agents` files.
- **`grok-models.py`** runs `grok models` once a day and stores the list in `~/.cache/cross-model-delegation`.
- **`codex-guard.sh`** does nothing until you add it as a hook. Then it reads each shell command before it runs and blocks raw `codex exec`.
- **`setup.sh <name>`** creates `~/.claude-<name>` with links back into `~/.claude`, and a `claude-<name>` launcher in `~/.local/bin`.
- **`claude-alt.sh`**, the program behind that launcher, starts Claude Code on the second login without any Anthropic key from your shell. First `sync_config.py` copies MCP server and project settings from `~/.claude.json`, never the sign-in. A key written directly into an MCP server's settings is copied with it.
- **`accounts.py`** stores the usage numbers Claude Code gives your statusline in `~/.claude/claude-accounts-usage.json`, once you add it to the statusline.
- **`session_ctl.py`** reads its own session's transcript, for the context size and to check that a message arrived, and looks at the process list. It types into its own cmux pane, and only while that Claude is idle and nobody is typing. A switch sends the whole conversation to your other Claude account. Claude Code asks you first, and the script leaves that question to you. It logs to `~/.claude/state`, and a first message waits there in a file until it has arrived.
- **`ctx-hint.py`** does nothing until you add it as a hook. Then it reads the size of the session from its transcript and prints one line when it is time to compact.

No script reads a login token or password file. `grok-run.sh` checks that grok's login file exists, without opening it.

## Classes and what they run

Claude picks the class; the wrapper sets the model, effort, sandbox, and flags. `--escalate` moves one rung up, allowed after a failure, or upfront when a wrong verdict would trigger something you can't undo. Every wrapper takes `--session` and `--resume <id>` for follow-ups, and prints `OUT=<file>` last.

### Codex (`codex-run.sh`)

| Class | Tier / effort | Sandbox | For |
|---|---|---|---|
| `commit` | fast / low | read-only | commit messages, renames, trivial mechanical work |
| `implement` | standard / medium | workspace-write | bounded, specified code changes |
| `explore` | standard / medium | read-only | ambiguous work that needs repo exploration or judgment |
| `ingest` | standard / medium | read-only | long-context, read-heavy extraction |
| `review` | frontier / medium | read-only | adversarial review, verdicts, architecture |
| `hardest` | frontier / high | read-only | after another class failed, or the hardest problems; `--escalate` is xhigh, `--effort ultra` adds Codex's automatic sub-agent delegation |
| `prose` | standard / medium | read-only | readability and copy editing of reader-facing text |

Models are resolved, not pinned. `codex-models.sh` reads Codex's own model list (`~/.codex/models_cache.json`, refreshed on every `codex` run) and picks each tier by model family, newest generation first: `frontier` is the newest Astra (GPT-6.3 Astra on 2026-12-30, 4x Sol's credits), `standard` the newest Sol (GPT-6.2 Sol), `fast` the newest Luna (GPT-6 Luna). It follows the server's `upgrade` pointer and falls back a tier if a family disappears. It does not use catalog rank, which is picker order: on 2026-09-22 the catalog listed GPT-6 Sol above GPT-6 Astra. Versions are compared zero-padded, so `gpt-6.1-sol` outranks `gpt-6-sol`; until a fix on 2026-09-30 the unpadded sort kept routing to the older Sol. A new release is picked up on the next call once the CLI is new enough to list it. `codex-models.sh check` shows the list, the resolved tiers and whether your `~/.codex/agents` files have drifted; `sync-agents` rewrites them.

`--effort <level>` changes effort within a class (`low` to `max`, plus `ultra` where the model supports it). `--model <slug>` pins one model for one call, for an A/B test. `--priority` asks for Codex's Fast service tier: 2x the Standard rate on GPT-6.3 Astra, GPT-6.2 Astra and GPT-6.2 Sol; on GPT-6.1 and GPT-6 models 2.5x of your included usage, or 2x of purchased credits. ChatGPT Business is charged the Standard rate for Fast through 2026-12-31 ([Codex pricing](https://learn.chatgpt.com/docs/pricing#speed-multipliers), checked 2026-12-30). For that price OpenAI's [speed page](https://learn.chatgpt.com/docs/agent-configuration/speed) shows "1.5x speed", and Codex's own model list says 2x. Without the flag the wrapper sends `service_tier="default"`, so a default set elsewhere can't switch a run to Fast.

The wrapper also passes `--ignore-user-config` (it drops about 20 MCP servers and 50 plugins that otherwise start up for minutes), an explicit sandbox, `</dev/null` (a background run otherwise hangs), output to a file, and the [openai/codex#31814](https://github.com/openai/codex/issues/31814) feature flags so an orchestrator on a multi-agent v2 model can route cheaper workers. `--ignore-user-config` alone does not make Codex headless: on codex-cli 0.177.4 (2026-12-13) ChatGPT connectors (over 1,800 tools), bundled plugin servers, computer use and web search still loaded. The wrapper turns off every feature whose name contains plugin, computer or browser, plus apps, then reads `codex features list` with the same overrides and exits 3 before sending the prompt unless each one reads false. Web search is off by config (`web_search="disabled"`); `--web` sets it to live. `--apps gmail,slack` turns on only the read-only tools of the connectors you name, and `--list-apps` lists the connectors in Codex's local cache. A Codex login made with `codex login --with-api-key` still bills that key.

### Gemini (`agy-run.sh`)

The Antigravity CLI (`agy`) replaced the consumer Gemini CLI, which Google retired in June 2026. It runs on a Google AI Pro or Ultra plan through a Google account login, with no API key. Neon is the default. Carbon uses several times more of the shared quota per task, so it runs only on `hardest` and as the planner of an escalated `task`. Orchestrator pairs a planner with a faster executor in one conversation; the executor is Gemini Helium, or Gemini 4 Hydrogen where Helium isn't available ([Google's model guide](https://antigravity.google/docs/models/), checked 2026-12-30).

| Class | Model | `--escalate` | For |
|---|---|---|---|
| `prose` | Gemini 4 Neon (Medium) | Neon (High) | drafting, rewriting, critiquing tone |
| `review` | Gemini 4 Neon (Medium) | Neon (High) | a second opinion on a draft, plan, argument, or code |
| `hardest` | Gemini 4 Carbon (High) | (top rung) | two reviewers disagree on a blocking point, or one last red team before something you can't undo |
| `task` | Orchestrator (Neon): Neon plans, Helium executes | Orchestrator (Carbon) | multi-step investigation of a `-C` folder |
| `fast` | Gemini Helium (Low) | Helium (Medium) | extraction, mechanical edits, large-file reads |
| `image` | Gemini 4 Neon (Medium) | Neon (High) | images: the model writes the brief and agy's image tool renders it with a fixed model |

The wrapper defines its own agy agent for each call, so your global agy rules, skills, plugins and MCP servers don't load. Without `-C` agy can only read and search the web. With `-C` it has a shell and can edit that folder, so pass a folder it may change, or a copy. `agy usage` prints the 5-hour and weekly quota with no model call. agy also serves Claude Opus and Sonnet 5.5 from a separate, small Claude and GPT pool on the same plan, a fallback for self-contained prompts when your Claude quota is tight. Details: [`references/gemini-agy.md`](skills/cross-model-delegation/references/gemini-agy.md).

### Grok (`grok-run.sh`)

Grok Build (`grok`) runs on a SuperGrok plan through a grok.com login. The wrapper uses the newest plain `grok-X.Y` from `grok models` (grok-4.7 on 2026-12-30, found by `grok-models.py` and cached 24 hours), so a release needs no edit.

| Class | Effort | For |
|---|---|---|
| `review` | medium | an opinion or approval vote from a fourth family on a draft, plan, argument, or code |
| `prose` | medium | critique of reader-facing prose |
| `research` | medium, web and X search on | what changed this week, launches, what practitioners are saying |
| `task` | medium | read-only investigation of a `-C` folder |
| `fast` | low | extraction, classification |

Every run is read-only: built-in tools are cut to `read_file`, `grep` and `list_dir` (plus web search and fetch on `research` and `--web`), MCP tools are removed, `--sandbox read-only` is set, and the working folder is an untrusted temp folder, so Grok's imported Claude Code hooks and project rules don't load. Read-only limits writes, not reads: Grok can read any file your account can, and `-C` only tells it where to look. Search depends on your grok version, plan and settings; a `research` run that had no search tool says so in OUT and exits 1. A high-effort review of a folder took 16 minutes and about 1% of the weekly allowance on 2026-12-04, so `review` defaults to medium. Details: [`references/grok.md`](skills/cross-model-delegation/references/grok.md).

## Agent templates

`agents/` holds four runners (`codex-runner`, `agy-runner`, `grok-runner`, `claude-runner`), each of which runs one wrapper call as a subagent you can open and returns its answer word for word, and nine templates with a pinned model and effort and a set output format:

| Agent | Model / effort | Edits files? | For |
|---|---|---|---|
| `bug-investigator` | opus / high | no | the root cause of a bug: reproduce it first, then test hypotheses that can be proven wrong |
| `test-writer` | opus / high | tests | tests in the project's own style, run and seen to fail |
| `doc-writer` | opus / medium | docs | docs written from the code, with the commands in them run |
| `red-teamer` | opus / high | no | the strongest objections to a plan before you commit to it |
| `adversarial-verifier` | sonnet / high | no | trying to refute another agent's diff, draft or data |
| `researcher` | sonnet / medium | a findings file | a question that needs several searches or sources |
| `deep-research` | sonnet / high | a findings file | a large topic: one reader per angle, then its own check of the main claims |
| `pr-preparer` | haiku / low | no | pull request title, description and test plan from the real diff |
| `dependency-auditor` | haiku / low | no | known vulnerabilities, outdated major versions, license problems |

To change a pin, copy the file to `~/.claude/agents/` and edit it. To write your own, start from [`docs/agent-template.md`](../docs/agent-template.md). Run a verifier on a different model than the one that did the work, or on another family through `codex-run.sh review`, because different models catch different errors.

## Two Claude logins, one configuration

Claude Code ties its login to the config folder (on macOS a Keychain item named after the folder; the docs say other platforms keep `.credentials.json` inside it), so `/login` inside a session swaps the account for every session on that folder. The `claude-accounts` skill gives the second account its own folder instead, filled with links back to `~/.claude`:

```bash
~/.claude/skills/claude-accounts/scripts/setup.sh personal   # creates ~/.claude-personal and a claude-personal launcher
claude-personal auth login                                    # once, in the browser
```

With a plugin install, the script is in the plugin's folder; ask Claude to "set up a second Claude login" and it runs it.

- `claude` and `claude-personal` stay signed in at the same time, with the same settings, CLAUDE.md, skills, agents, hooks, plugins, and local MCP servers. claude.ai connectors come from each account's own claude.ai settings.
- Sessions are shared, so `/exit` and `claude-personal --resume <id>` continues the same conversation on the other account. That sends the whole conversation to the other account, and Claude Code asks first.
- `alt-run.sh` runs one headless task on the other login and returns the result file, the same contract as `codex-run.sh`. Agent-tool subagents always run on the caller's login, so this is the way to put a task on the other one. To resume a session the other account started, it needs `--allow-account-switch`.
- `accounts.py segment` adds both logins' 5-hour and weekly usage to a statusline: `main 5h 48% (4h25m) 7d 16% | personal 5h 0% 7d 0%`. Its only source is the `rate_limits` object Claude Code passes to the statusline, so it reads no credentials and makes no network calls, and the other login's numbers are as fresh as its last render.

Tested on macOS with Claude Code 2.1.318 and two logins on different plans.

## Letting Claude compact and switch logins itself

Claude can't run slash commands. In [cmux](https://github.com/manaflow-ai/cmux), a terminal with a socket API, the `session-control` skill's `session_ctl.py` can type them into Claude's own pane. It types only while the Claude it was started from is running, in front in its pane, and showing an idle prompt that nobody is typing in, and it looks again before each keystroke. When it can't be sure, it stops and says so in `~/.claude/state/session-ctl.log`.

- **Compacting at a natural break:** `ctx-hint.py`, an optional UserPromptSubmit hook, adds a `CONTEXT <n>k` line once the session passes 250k tokens (`CTX_HINT_K`). Claude then compacts at the end of a turn that finished a piece of work, with `/compact` instructions naming the open threads, paths and IDs the summary must keep. `compact --then "/command"` runs one more command afterwards. Automatic compaction stays as the backstop.
- **Moving to another login:** `session_ctl.py switch <name>` compacts first when the context is large, types `/exit`, waits for the process to end, and types `claude-<name> --resume <id>` with the original launch flags. It needs an exact session id, never a guess.
- **MCP servers mid-session:** editing `~/.claude.json` doesn't load a server into a running session; `session_ctl.py mcp enable <name>` types `/mcp enable` instead.

Tested end to end on macOS: a throwaway session compacted, exited, resumed on the second login, and answered the follow-up message. Outside cmux the skill tells you which commands to type.

## Optional: the guard hook

`codex-guard.sh` blocks a raw `codex exec` and names the wrapper instead; put `CODEX_RAW=1` in front of a command to let it through. It needs `jq`. Add it to `~/.claude/settings.json` with the full path to the script. With a plugin install that is `~/.claude/plugins/cache/cross-model-agent-delegation/cross-model-delegation/<version>/skills/cross-model-delegation/scripts/codex-guard.sh`; change the version after each update.

```json
{
  "hooks": {
    "PreToolUse": [{
      "matcher": "Bash",
      "hooks": [{ "type": "command", "command": "/full/path/to/codex-guard.sh", "timeout": 10 }]
    }]
  }
}
```

## Privacy

The plugin collects nothing, has no telemetry and runs no server. What you delegate goes to OpenAI, Google, xAI or Anthropic under your own account and their terms.

## Remove it

```bash
claude plugin uninstall cross-model-delegation@cross-model-agent-delegation
```

Then delete `~/.claude/delegated-jobs` and `~/.cache/cross-model-delegation` if you don't want the run records, and remove `~/.claude-<name>` and its `claude-<name>` launcher in `~/.local/bin` if you set up a second login.

## Tests

`python3 -m unittest discover -s skills/<skill>/tests` for each skill, and `claude plugin test .` for the pane. They use fake command line tools: no network, no sign-in.

## License

MIT, as set in `plugin.json` and the repository's `LICENSE`.
