# Template for your own pinned agent

Save the block below as `~/.claude/agents/<name>.md` (all your projects) or `.claude/agents/<name>.md` (one project), then edit it. This file lives in `docs/` on purpose: Claude Code loads every Markdown file in an `agents/` folder as a real agent, a template included.

```markdown
---
name: agent-name
description: What it does, and when Claude should hand work to it. Claude picks agents by this line.
model: sonnet
effort: medium
tools: Read, Grep, Glob
---

You do one job: <the job>.

## Process

1. <first step, and how to tell it is done>
2. <next step>

## Output

**Result:** <the answer first>
**Evidence:** <file:line, command output or link for each claim>
**Not checked:** <what is missing, and what would settle it>

Stay under about 300 words. Write anything longer to a file and return its path.

## Rules

- Do the task in the prompt and nothing more.
- If you lack a tool, a file or context you need, stop and say what is missing.
- <what this agent must never do>
```

## Notes on each part

- **`model`:** with no model set, the agent runs on the model of whatever started it. Pin `haiku` for mechanical work with a clear rule, `sonnet` for most work, `opus` for work where a wrong answer is expensive.
- **`effort`:** `low`, `medium`, `high`, `xhigh` or `max`. Raise it before you move to a bigger model.
- **`tools`:** list only what the job needs. Leave out `Edit` and `Write` for an agent that should only report. `Bash` can still change files, so leave it out too when read-only has to be certain. Add `Agent` only if it should start agents of its own.
- **`description`:** keep it short. Claude Code loads every agent's description into each session and warns when yours pass 15,000 tokens together.
- **Output:** the final message is all the caller gets, and it is re-read on every later turn. Say what it must contain.
- **In a plugin:** `hooks`, `mcpServers`, `permissionMode` and `initialPrompt` are ignored.

Check the files with `claude plugin validate ~/.claude/agents`. The full list of fields is in the [subagents docs](https://code.claude.com/docs/en/sub-agents#frontmatter-reference) (read 2026-12-30).
