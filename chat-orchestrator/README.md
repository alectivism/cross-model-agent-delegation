# chat-orchestrator

One chat that runs your other agent chats. It starts them, collects what they deliver, keeps a numbered list of the questions that need you, carries your short answers back, and remembers all of it after a compaction.

```bash
claude plugin install chat-orchestrator --marketplace alectivism/cross-model-agent-delegation
```

In Codex: `codex plugin marketplace add alectivism/cross-model-agent-delegation && codex plugin add chat-orchestrator@cross-model-agent-delegation`. The Claude Code form needs Claude Code 2.1.275 or later; inside a session, type `/plugin install chat-orchestrator --marketplace alectivism/cross-model-agent-delegation`. For one skill in any agent: `npx skills add alectivism/cross-model-agent-delegation --skill orchestrator` (or `agent-chats`, `home-chat`, `handoff`).

Four skills, each of which also works alone:

| Skill | Use it when |
|---|---|
| `home-chat` | You run several Claude Code chats and want to ask one of them "what's waiting on me?". No cmux, no setup. |
| `orchestrator` | You want one chat to coordinate the work: it numbers its questions for you, so you can answer "yes 7", and it tracks workers and chats on disk. |
| `agent-chats` | You use [cmux](https://cmux.com) on a Mac. Agents can open a chat in a new tab, wait for its result, message it and close it, across Claude Code, Codex, Antigravity and Grok. |
| `handoff` | Work spans several sessions. The agent keeps a decision log, `HANDOFF.md`, that the next session continues from. |

## First use

1. Install the plugin with the command above, then start a new session.
2. Open Claude Code in a folder of its own: `mkdir -p ~/orchestrator && cd ~/orchestrator && claude`.
3. Say: "Be my orchestrator. Record this folder as home and show me the worker rules." It records the folder and copies `worker-rules.md` into it for you to edit.
4. Give it work: "Have one worker update the acme-site docs and another check the links. Ask me before anything goes live." Its questions come back numbered.
5. Answer by number: "yes 1, drop 2". Later, or after a compaction, ask "What's waiting on me?" and it lists every open question in full.

**Without cmux,** all of this works: the workers are subagents and background commands, and the questions, your answers, your standing rules, and the log live in `~/.claude/state/orchestrator/` the same way. What you don't get is chats in their own tabs: opening, messaging, waiting for, and closing them needs `agent-chats`, which needs macOS with cmux 0.65 or newer. `home-chat` and `handoff` never need cmux. The table below has the detail.

## What works where

| | Linux | macOS | macOS with cmux 0.65+ |
|---|---|---|---|
| `orchestrator`: asks, rules, workers, log | yes | yes | yes |
| `orchestrator`: pull request checks | with [`gh`](https://cli.github.com) signed in | with `gh` signed in | with `gh` signed in |
| `orchestrator`: are the other chats still open? | no | no | yes, with `agent-chats` installed beside it |
| `agent-chats`: open, list, message, wait, close | no | no | yes |
| `agent-chats`: `said`, check what the user typed | yes | yes | yes |
| `home-chat` | Claude Code chats | Claude Code chats | Claude Code chats |
| `handoff` | yes | yes | yes |

The scripts need Python 3.9 or newer and nothing else.

What `agent-chats` can do with each agent:

| | Claude Code | Codex | Antigravity | Grok |
|---|---|---|---|---|
| Open a chat | yes | yes | yes | yes |
| `wait` prints | the whole reply | the whole reply | its screen | its screen |
| A message wakes an idle chat | yes | yes, with one typed line | yes, with one typed line | no, it waits for the next turn |
| `close` | yes | yes | no | no |

`close` leaves Antigravity and Grok tabs to you, because nothing there shows whether a person typed in them.

## Good to know

- **Permission prompts stay on:** Chats that an agent opens start the way your agent normally starts. When one stops at a permission prompt, `wait` ends and tells the opener, who tells you.
- **New folders:** Claude Code and Codex ask whether to trust a folder they haven't seen. That is your decision: the script reports the question and never answers it.
- **Closing is careful:** `close` acts only on a chat that this tool opened, that has finished with `Safe to close`, and that nobody typed in. It has no force option. The conversation stays on disk, and `close` prints the command that opens it again.
- **`said` catches mistakes, not attackers:** It checks that you typed the words another agent quotes. A program that can type into your terminal could type them there too.
- **Your own launch arguments** go in `~/.config/agent-chats/config.json`, such as `{"args": {"claude": ["--model", "opus"]}}`. Any flag you put there applies to every chat that an agent opens.

## What it reads, writes, and sends

- **Reads:** Claude Code's session files and transcripts (`~/.claude`, `~/.claude-*`), Codex's session files for chats it opened, and cmux's list of tabs and their screens. It opens no sign-in or token file.
- **Writes:** `~/.claude/state/orchestrator/` (the store), `~/.local/state/agent-chats/` (which chats were opened, and their first messages until they are closed), `~/.claude/home-chat.json` (the numbers of your chats), and `HANDOFF.md` in your projects.
- **Sends:** nothing over the network, except `gh` asking GitHub about pull requests that you gave it. Messages to other chats go through cmux on your Mac. The chats themselves use your normal agent plans.
- **Runs:** only when an agent calls it. No background job is installed.

The transcript formats of Claude Code and Codex are not documented and can change. If a command finds nothing after an update of either, that is the first thing to suspect. Tested on 2026-12-30 with cmux 0.65.2, Claude Code 2.1.358 and Codex 0.180.0.

## Remove it

```bash
claude plugin uninstall chat-orchestrator@cross-model-agent-delegation
codex plugin remove chat-orchestrator@cross-model-agent-delegation
```

Then delete the two folders and the file under **Writes**, if you don't want to keep them.
