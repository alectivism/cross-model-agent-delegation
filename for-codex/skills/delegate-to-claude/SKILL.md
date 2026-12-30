---
name: delegate-to-claude
description: Hand work from Codex (or any agent with a shell) to the Claude Code CLI. Use for "ask Claude", "get Claude's verdict", a second opinion or review from another model family, moving work to your Claude subscription, running on a second Claude login, or choosing a Claude model and effort for a worker. Covers one-off calls, follow-up conversations, and read-only or editing workers.
---

# Delegating to Claude Code

Two reasons to send work to Claude. Another model family catches errors that a second pass by your own family would agree with. And Claude and ChatGPT subscriptions have separate limits, so work moved across doesn't use up yours.

## One command

Never put `claude -p` flags together by hand. Pick a class and run the wrapper. It chooses the model, effort, permission mode and tools, leaves out MCP servers and skills, and keeps API keys out of the run.

```bash
scripts/claude-run.sh <class> [options] "<full-context prompt>"
# the last line printed is OUT=<file>: read that file
```

The path is relative to this skill's folder.

| Class | Model / effort | May edit files | Use for |
|---|---|---|---|
| `commit` | Haiku / low | no | commit messages, renames, trivial mechanical work |
| `implement` | Sonnet / high | yes | a small, fully specified code change |
| `explore` | Sonnet / medium | no | a question that needs reading around a repo, or judgment |
| `ingest` | Haiku / medium | no | long, read-heavy extraction |
| `review` | Sonnet / high | no | reviews, second opinions, verdicts, architecture |
| `hardest` | Opus / high | no | a cheaper class failed, or the problem is truly hard |

| Option | What it does |
|---|---|
| `--escalate` | one rung up: Sonnet for the Haiku classes, more effort for `implement` and `explore`, Opus for `review` |
| `--effort <level>` | `low`, `medium`, `high`, `xhigh` or `max`; the model stays |
| `--write` / `--web` | let a read-only class edit files / add web search and fetch |
| `--no-tools` | no tools at all, for a prompt that holds text from strangers |
| `--session`, `--resume <id>` | keep the conversation (prints `SESSION=<id>` before `OUT=`) / continue it |
| `--login <name>` | run on another Claude login, through its `claude-<name>` launcher |
| `--allow-account-switch` | with `--resume`: continue a conversation another account started |
| `--budget <usd>` or `none` | stop once the run has cost this much at API prices. Default 20, or `CLAUDE_RUN_BUDGET_USD` |
| `-C <dir>`, `-o <file>`, `--json` | working folder / output file / Claude's raw JSON result |

**Run it outside Codex's workspace sandbox:** ask for approval when you start it. Inside the sandbox Claude Code can't reach its login or the network, and OUT says `Not logged in` even though the user is signed in.

Exit status: 0 worked, 1 failed (the reason is in OUT), 2 bad usage or something isn't installed.

- **Choose a class, not flags.** If none fits, say so. Use `--escalate` after a cheaper run failed, or up front when a wrong answer would cause something you can't undo, and say which.
- **More effort is not always better.** On 23 coding tasks Opus 5.5 scored 91.1 at `high` and 90.7 at `xhigh`, for 26% more money ([VulcanBench](https://vulcanbench.com/benchmarks/swe-v4-gemini4-neon-v332.html), 2026-11-21).
- **The budget is a size limit, not a bill.** A subscription isn't charged for it. It is checked between turns, so a run ends a little over it. OUT says what to look at and how to go on.
- **Long runs:** start the command in the background and read OUT when it ends.

## What a worker can and can't do

- **Read-only means no shell.** Read-only classes get `Read`, `Glob` and `Grep`. If the task needs a diff, test output or `git log`, run it yourself and paste the result into the prompt. The worker can read any file under the `-C` folder.
- **`implement`, or any class with `--write`, edits files without asking.** Shell commands your Claude settings don't already allow are refused, so run the tests yourself. Point `-C` at the smallest folder that holds the work.
- **It reads the `CLAUDE.md` files for the folder it runs in, and your Claude Code hooks run.** Point `-C` at the project whose rules should apply.
- **No MCP servers and no skills.** What the worker needs is in the prompt, in the folder, or on the web with `--web`.

## Writing the prompt

- The worker has seen none of your conversation. Give it the goal, the files, what you already ruled out, and what "done" looks like in one sentence.
- For a review, ask it to refute: "Find what is wrong with this" gets more than "What do you think?".
- Name the shape of the answer you want: a list of findings with file and line, a yes or no with the reason, a patch.
- Its answer is a claim. Run the check yourself before you act on it.

## Accounts and conversations

- `--login` needs a second login set up as `claude-<name>`. The `claude-accounts` skill in the `cross-model-delegation` plugin does that.
- Claude Code stops when a conversation started on one account would continue on another, because the whole history is then sent under the second account. Add `--allow-account-switch` only when that is what you want. If the accounts belong to different organizations, ask the user first.
- `ANTHROPIC_API_KEY` in your shell is not passed on. With it, Claude Code would bill the API instead of the subscription.

## Gemini and Grok

This skill only drives Claude. The `cross-model-delegation` plugin in the same marketplace has wrappers for Gemini (`agy`) and Grok, and they work from Codex too: `codex plugin add cross-model-delegation@cross-model-agent-delegation`, then follow that skill.

## Why the wrapper does what it does

Useful when you must call `claude -p` yourself. Checked on Claude Code 2.1.358, 2026-12-30.

- **Full model ids:** `claude-haiku-5-5`, `claude-sonnet-5-6`, `claude-opus-5-6`. An alias such as `haiku` moves to a newer model when Anthropic changes it. `modelUsage` in the JSON result shows which model ran; don't ask the model.
- **The prompt goes in on stdin.** `--tools`, `--add-dir`, `--allowedTools` and `--mcp-config` take any number of values and swallow a prompt that follows them. The error then says no prompt was given.
- **`--strict-mcp-config` without `--mcp-config` drops every MCP server.** Their tool definitions would otherwise be sent on every turn.
- **Not `--bare`.** It drops configuration too, but it ignores a subscription login and wants an API key.
- **Not plan mode as a lock.** It blocks writes, but the worker then writes a plan and asks whether to go on. Leaving Bash out of the tools is a stronger lock.
- **There is no working-folder flag.** The wrapper changes folder first.

`scripts/claude-guard.sh` is an optional hook that blocks raw `claude -p` calls and names the wrapper instead. `CLAUDE_RAW=1` in front of a command lets it through. It needs `jq`. Setup is in the plugin's README.
