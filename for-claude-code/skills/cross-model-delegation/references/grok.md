# Grok through the Grok Build CLI (`grok`)

Grok Build is xAI's coding CLI. It runs on a SuperGrok plan through a grok.com sign-in, so a run uses the plan's weekly allowance and no API billing. Checked on grok 2.0.31, 2026-12-30, unless a line says otherwise.

## Setup

1. [Install Grok Build](https://docs.x.ai/build/overview), then run `grok login` once in a terminal.
2. For the time limit, have `timeout` or `gtimeout` on PATH (macOS: `brew install coreutils`). Without either, runs have no limit, and `--timeout` is refused.

The wrapper removes every exported `*_KEY` and `*_TOKEN` variable for its call. When the sign-in has lapsed, the run fails and says so, and it doesn't move to API billing.

## Run it

```bash
scripts/grok-run.sh [--session | --resume <id>] [--model <id>] [--effort <e>] [--web] [--timeout <s>] [--max-turns <n>] [-C <dir>] [-o <file>] <class> "<full brief>"
```

Options go before the class.

| Class | Effort | Use for |
|---|---|---|
| `review` | medium | one more opinion or vote on a draft, plan, argument or code |
| `prose` | medium | critique of text |
| `research` | medium | live web and X search |
| `task` | medium | several steps of reading over a `-C` folder |
| `fast` | low | extraction, classification, mechanical reading |

- **Model:** the newest plain `grok-X.Y` that `grok models` lists, looked up once a day by `grok-models.py`. `grok-4.7` on 2026-12-30. Variants such as `-build-fast` cost more of the allowance and are never picked by themselves. `--model` or `GROK_MODEL` overrides.
- **Effort:** `--effort high` for a verdict that matters. On 1.0.100 such a review of a folder took 16 minutes and about 1% of a week's allowance, and it found four real defects. Run those in the background.
- **Limits:** 30 minutes and 40 turns, unless you pass `--timeout` or `--max-turns`. A run cut off by the turn limit exits 0, with a note in OUT that the answer is incomplete.
- **Follow-ups:** `--session` prints `SESSION=<id>`, and `--resume <id>` continues it with the same class and `-C`. The session lives in a temp folder, so it is gone when your system clears that.
- Exit 1 means the run failed, and OUT says why. The raw result is at `<OUT>.json`, errors at `<OUT>.err`, and the brief as sent at `<OUT>.prompt`.

## Search: check it on your setup

`research` and `--web` ask Grok to use its own web and X search. Whether Grok has it depends on your version, plan and settings:

- On 1.0.100 (2026-12-04) `research` worked. One run answered with ten turns of searching in 77 seconds.
- On 2.0.31 (2026-12-30) the run was given no search tool, with search switched off in grok's own config. Search with a default 2.x config is untested. If `disable_web_search = true` is in your `~/.grok/config.toml`, take it out and try again.

The wrapper tells Grok to say so when it has no search. Then it writes that to OUT and exits 1, so you never get an answer from memory that looks researched. Use another search tool for that question. The other classes don't need search.

## What a run can and can't do

- **Tools:** it can read files, search in them and list folders. No shell, no edits, no sub-agents, no MCP servers. `research` and `--web` add search and page fetching.
- **It is read-only twice over:** the edit tools are missing, and grok's own read-only sandbox lets the process write only to `~/.grok` and temp folders.
- **Reading isn't limited to `-C`.** Grok can read any file your account can, and what it reads goes to xAI.
- **Your setup stays out.** It works in a new empty folder, with grok's import of Claude Code and Cursor settings off, so your `CLAUDE.md` and hooks don't load. `-C` is named in the brief, and grok reads it by full path.
- **No memory, no self-update, no browser window** during a run.
- It can't start inside another sandbox, such as Codex's. Run it outside.

These limits were tested one by one on 1.0.100. On 2.0.31 a run was given only the reading tools, and a read of a `-C` folder worked.

## What it costs

`grok usage` can't report the plan's allowance from a script. Open `grok` and type `/usage`. The dollar figure the wrapper prints is the price at API rates, $2 / $6 per million tokens in and out up to 200,000 and $4 / $12 above ([pricing](https://docs.x.ai/developers/pricing)). A plan isn't billed for it.

## If you also use grok by itself

On first start, grok offers to import your Claude Code settings: MCP servers, permission rules, skills and hooks. The hooks then run in every grok session in a folder you trust. Some hooks edit Claude Code's own files, so look through `~/.grok/hooks/imported-from-claude.json` and keep only the ones you want. The wrapper runs none of them.
