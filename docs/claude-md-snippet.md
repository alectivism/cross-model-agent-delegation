# CLAUDE.md snippet: delegation and routing rules

Add to `~/.claude/CLAUDE.md` (personal, all projects) or a repo's `CLAUDE.md`. Rules files are always in context; that's what makes them the right layer for routing defaults (a skill only loads when Claude decides it's relevant).

This file covers delegation. General working rules (replies, decisions, writing, verification, safety) are in [`claude-md-rules.md`](claude-md-rules.md), with [`agents-md-rules.md`](agents-md-rules.md) for Codex and [`gemini-md-rules.md`](gemini-md-rules.md) for Antigravity.

```markdown
## Subagent routing

Orchestrator-worker split: the session model plans, judges, and synthesizes;
workers do the work. Fan independent subtasks out in parallel; workers loop
to completion and return summaries only, keeping their noise out of the main
context.

Default subagents to **sonnet** — it handles review, search, docs-lookup,
summarization, extraction, and bulk/mechanical work. Reserve the top-tier
model for deep reasoning, architectural judgment, tricky debugging, and
high-stakes long-form prose.

**The inheritance trap:** a subagent whose definition has no `model:` field
defaults to `inherit` — it silently runs on the session model. Built-in agent
types (`general-purpose`, `Explore`, `Plan`, `fork`) have no pin either. So
when spawning a built-in or ad-hoc subagent for non-deep work, ALWAYS pass
`model: "sonnet"` in the Agent call. Custom agents in `~/.claude/agents/` pin
`model:` (and optionally `effort:`) in frontmatter — prefer them.

## Codex CLI (shelling out)

When shelling out to the Codex CLI non-interactively, always use the wrapper:
`~/.claude/skills/cross-model-delegation/scripts/codex-run.sh <class> "<prompt>"`
(classes: commit, implement, explore, ingest, review, hardest, prose). It pins
model+effort per class and passes `--ignore-user-config`, which drops all MCP
servers and plugins (the multi-minute cold-start). Note `-c 'mcp_servers={}'`
does NOT work — TOML table overrides merge, so an empty table is a no-op.
Put full context in the prompt (MCP off means Codex can't look things up);
add `--web` if it needs web search. Read the file printed as `OUT=<path>`;
never pipe codex stdout through head/tail.

## Gemini (Antigravity CLI)

For writing work (drafts, rewrites, a third-family read on prose), use
`~/.claude/skills/cross-model-delegation/scripts/agy-run.sh <class> "<prompt>"`
(classes: prose, review, hardest, task, fast, image). It runs Gemini 4 Neon
by default, Helium for mechanical work, and Gemini 4 Carbon for `hardest` or
`--escalate`, on your Google AI subscription, never an API key. Codex `review`
stays the code reviewer. It sees only the prompt, the folder you give it with
`-C` (where it can write) and its own earlier turns on `--resume`.

## Grok (Grok Build CLI)

For a fourth opinion or approval vote, or live web and X research, use
`~/.claude/skills/cross-model-delegation/scripts/grok-run.sh <class> "<prompt>"`
(classes: review, prose, research, task, fast). It runs the newest Grok on your
SuperGrok login, read-only. Add it beside the Claude and Codex runs when the
stakes are high; treat disagreement between families as the finding.

## Follow-ups

All three wrappers take `--session` on the first call and `--resume <id>` on
later ones (options before the class for agy and grok). Capture the
`SESSION=<id>` line printed before `OUT=`.
```
