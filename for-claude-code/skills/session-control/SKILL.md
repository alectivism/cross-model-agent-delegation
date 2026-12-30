---
name: session-control
description: Run slash commands in this Claude Code session yourself, through its cmux pane. Use to compact at a good moment (a CONTEXT line appears, or the user says "compact"), to run a command such as /effort right after a compaction, to move this conversation to another Claude login (an ACCOUNTS line suggests a switch, or "switch accounts"), or to turn an MCP server on or off mid-session. Needs cmux on macOS.
---

# Session control: compact, switch logins and turn MCP servers on or off

Claude can't run slash commands. [cmux](https://github.com/manaflow-ai/cmux), a terminal app for macOS, can type them into this session's pane once the turn ends. `${CLAUDE_SKILL_DIR}/scripts/session_ctl.py` does that. Outside cmux (`$CMUX_SURFACE_ID` is unset), tell the user the exact commands to type instead. Other agents: read `${CLAUDE_SKILL_DIR}` as this skill's folder.

It types into the user's own terminal, so it is careful:

- It types only while the Claude process that started it is alive, in front in its pane, idle, and still in the same conversation. It checks that again before every keystroke.
- It never types over text the user is writing or into a dialog. It waits, and gives up after a while.
- It reads the prompt box after typing and presses Enter only when the box holds exactly its command.
- A Claude started by another Claude can't use it to type into its parent's pane.
- When it isn't sure, it stops and writes the reason to `~/.claude/state/session-ctl.log`. Read that file after a failure.

`session_ctl.py ctx` prints the context size in k tokens. `session_ctl.py <command> --help` lists every option.

## Compact at a natural break

Claude Code compacts by itself when the window is nearly full, often in the middle of a task. This hook gives an earlier signal. Add it to `~/.claude/settings.json` with the real path of the script:

```json
"UserPromptSubmit": [{"hooks": [{"type": "command", "command": "python3 /path/to/session-control/scripts/ctx-hint.py"}]}]
```

Below 250k tokens it says nothing (`CTX_HINT_K` changes that). From 250k it adds `CONTEXT <n>k (>=250k): compact at the next natural break` to the turn. Then decide at the **end** of your turn:

- **Compact** when the work just reached a natural break and more work follows: something is finished or committed, or the next request is a new topic.
- **Don't** in the middle of debugging, while you still need exact strings, line numbers or tool output, or while subagents or background jobs will still report back. Don't when the conversation is over either.

```bash
python3 ${CLAUDE_SKILL_DIR}/scripts/session_ctl.py --detach compact --focus "<what the summary must keep>" [--then "/effort high"]
```

- **Always write a focus.** Number the open threads and name the files, ids, decisions and anything that waits on the user. One line, at most 1,300 characters. If it needs more, write it to a file and name the file.
- **`--then`** types one slash command after the compaction. That is a good moment to change the effort, because the prompt cache is rebuilt anyway. `/effort` also saves the level as the default for new sessions.
- **It skips** when the context is under `--min-k` (default 250), when this pane was compacted in the last 45 minutes (`--force` overrides), and when nothing could be typed for 5 minutes (`--expire`): by then the conversation has moved on.
- Say in your reply that you are compacting now, then end the turn. The command can't run until you do.

## Move this conversation to another login

The `claude-accounts` skill gives each extra login a `claude-<name>` launcher. Use this when the ACCOUNTS line shows `switch=<name>` or the user asks.

```bash
python3 ${CLAUDE_SKILL_DIR}/scripts/session_ctl.py --detach switch personal [--continue "<first message>"] [--work-closed] [--focus "..."]
```

`switch main` goes back to plain `claude`. What happens after your turn ends:

1. It compacts if the context is 200k or more. A smaller one isn't worth the wait. It compacts before the move, while this login still has the conversation in its cache, or after it with `--work-closed`, when this login has no usage left. `--compact before|after|no` and `--min-k` override that.
2. It types `/exit` and waits until Claude has ended.
3. It starts `claude-<name> --resume <session id>` in the same pane, with the flags this session was started with (`--flags` overrides).
4. **Claude Code asks the user whether the conversation may continue on the other account**, because that account then gets the whole history, and its organization's admins may be able to read it. The script waits up to 15 minutes for the answer. It never answers. Tell the user the question is coming.
5. It sends the first message, if you gave one.

- **First message:** `--continue`, or `--continue-stdin` for a long one, takes any length and any line breaks. It travels in a file and arrives as written. After a compaction on the new login, or with `--verify`, a long message arrives as a line that names the file. Give one only when work is unfinished and the user expects you to go on.
- **It refuses while a background task or a subagent of this session runs**, because `/exit` would end it. Wait for it, or pass `--allow-live-tasks` when losing it is fine. It notices subagents that wrote something in the last 2 minutes; check yourself that no quieter one is still working.
- **`--verify "<regex>"`** checks the reopened screen, for example for your statusline's account label, before anything else is sent.
- In the reply that starts a switch, say that you are moving to the other login, then end the turn.

## Turn an MCP server on or off

Editing `~/.claude.json` doesn't load a server into a running session. `/mcp enable <name>` does.

```bash
python3 ${CLAUDE_SKILL_DIR}/scripts/session_ctl.py mcp enable "<server name>"
```

Run it with Bash `run_in_background`, so that Claude Code wakes you when it is done. The log shows what `/mcp` answered. Then load the server's tools through tool search.

## When it stops

| In the log | What it means |
|---|---|
| `compact skipped: ...` | the reason follows; nothing was typed |
| `nothing was typed` | the session stayed busy, a dialog was open, or the user was typing |
| `the prompt box does not show exactly ...` | the command is in the prompt box, but Enter was not pressed. Tell the user to clear it |
| `still running 60s after /exit` | the conversation is still on the old login; the screen says why |
| `the shell did not take the command` | Claude has ended. Give the user the command from the log to paste |
| `did not open on the other login` | the same: the log holds the command to try by hand |
| `The message is kept in ...` | the first message was not sent; the file holds it |

Tested on Claude Code 2.1.358 and cmux 0.65.2, 2026-12-30: compact with a long focus and `--then`, a switch in both directions, a first message with line breaks and quotes, and the refusal while a background task ran. Offline tests: `python3 -m unittest discover -s ${CLAUDE_SKILL_DIR}/tests`.
