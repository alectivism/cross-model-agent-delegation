# CLAUDE.md snippet: delegation and routing rules

Add this to `~/.claude/CLAUDE.md` (all your projects) or a repository's `CLAUDE.md`. Rules files are always in context, so they are the right place for defaults. A skill loads only when Claude decides it is relevant.

Keep the sections for the plugins you installed and delete the rest:

| Section | Needs |
|---|---|
| Subagents | nothing (the agent names come from `cross-model-delegation`) |
| Codex, Gemini, Grok, Follow-ups | `cross-model-delegation` in Claude Code |
| Other chats | `chat-orchestrator` |

`agent-guards` and `prompt-extras` need no rules: they run on their own. `delegate-to-claude` is for Codex, and its rules go in `AGENTS.md`.

The paths below are for a skill copied to `~/.claude/skills/`. If you installed the plugin, the scripts sit in its own folder, and the `cross-model-delegation` skill tells Claude where.

General working rules (replies, decisions, writing, verification, safety) are in [`claude-md-rules.md`](claude-md-rules.md), with [`agents-md-rules.md`](agents-md-rules.md) for Codex and [`gemini-md-rules.md`](gemini-md-rules.md) for Antigravity.

```markdown
## Subagents

The main model plans, judges and writes the final answer. Hand self-contained
work to subagents when it is bulky, splits into independent parts, or would
fill this conversation with search results. Start independent ones in parallel.
Do small tasks here: a subagent costs more than one or two tool calls.

Give each one the full context (it sees none of this conversation) and say what
to report back. Its report is a claim: check it before acting on it.

Pick the model by the judgment needed:
- haiku: mechanical work with a clear rule (extraction, renames, listing)
- sonnet: the default (search, review, docs lookup, summaries, small edits)
- opus: unclear bugs, architecture, security, anything expensive to get wrong

**Always set the model.** An agent with no `model:` runs on this session's
model. `general-purpose`, `Explore` and `Plan` have none pinned, so pass
`model: "sonnet"` when you start one for ordinary work. A fork always runs on
this session's model. Prefer agents that pin their own: researcher,
deep-research, bug-investigator, test-writer, doc-writer, pr-preparer,
dependency-auditor, adversarial-verifier, red-teamer.

Run a subagent at high effort for unclear bugs, security and access work, and
code nobody will review. Use medium for the rest.

## Codex (OpenAI)

For code review, a second opinion on code, or work to move off this
subscription, use the wrapper and never raw `codex exec`:
`~/.claude/skills/cross-model-delegation/scripts/codex-run.sh <class> "<prompt>"`
Classes: commit, implement, explore, ingest, review, hardest, prose. The class
sets the model, effort and sandbox. Everyday classes run on GPT-6.2 Sol;
review and hardest run on GPT-6.3 Astra, which uses 4 times Sol's credits.
Put all the context in the prompt: Codex runs without MCP servers or plugins.
Add `--web` if it needs web search. Read the file printed as `OUT=<path>`, and
never pipe the output through head or tail.

## Gemini (Antigravity CLI)

For a critique of writing, a third opinion, or images:
`~/.claude/skills/cross-model-delegation/scripts/agy-run.sh <class> "<prompt>"`
Classes: prose, review, hardest, task, fast, image. It runs on your Google AI
plan, never an API key: Gemini 4 Neon by default, Helium for mechanical work,
Carbon for `hardest`. It sees only the prompt, the folder you pass with `-C`
(where it can write) and its own earlier turns.

## Grok (Grok Build CLI)

For live web and X research, or a fourth opinion:
`~/.claude/skills/cross-model-delegation/scripts/grok-run.sh <class> "<prompt>"`
Classes: review, prose, research, task, fast. It runs on your SuperGrok login
and can only read. When two model families disagree, report the disagreement.

## Follow-ups

Every wrapper takes `--session` on the first call and `--resume <id>` later
(for agy and grok, put options before the class). Keep the `SESSION=<id>` line
printed before `OUT=`.

## Other chats

- Work that needs its own chat, or a chat that runs others: the `orchestrator`
  and `agent-chats` skills (macOS with cmux).
- Which of my chats are waiting on me: the `home-chat` skill.
- Work that will outlast this session: keep a HANDOFF.md with the `handoff`
  skill, written before the work and not after it.
```
