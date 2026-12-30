# Organization instructions for Claude Team and Enterprise (chat, Cowork, Claude Code)

Organization instructions apply to everyone in your organization, in chat, Cowork and Claude Code. They go into every message, and they win over a person's own instructions when the two conflict. Only Owners and Primary Owners can set them, under **Organization settings > Organization and access**. The limit is 3,000 characters, and a change can take an hour to arrive. They don't apply in Claude for Excel, PowerPoint, Word or Outlook. ([Set organization instructions](https://support.claude.com/en/articles/14546867-set-organization-instructions), read 2026-12-30.)

That makes them the right place for a default that should always be on. A skill isn't: it loads only when Claude judges it relevant.

Below are two versions to paste. Use the first until you have given your organization a plugin with pinned agents, then switch to the second.

**Before you ship pinned agents:**

> If subagent tools are available, delegate self-contained subtasks (research, retrieval, review, summarization, bulk edits) to subagents, and set each one's model instead of letting it inherit this session's. Use Sonnet by default, Haiku for mechanical work with a clear rule, and Opus only for hard analysis or high-stakes checks. If the tool takes an effort setting, use medium, or high for hard analysis and checks. Prefer a purpose-built agent over a general-purpose one when it fits. Run independent subtasks in parallel. Don't delegate when explaining the task costs more than doing it. A subagent sees none of this conversation and returns only a final message, so give it full context and tell it what to report back: findings, evidence and sources in a short brief, not raw output. Keep planning, synthesis and final drafting in the main conversation.

**After you ship pinned agents** (replace the names in brackets with yours):

> Hand self-contained subtasks (research, retrieval, review, summarization, bulk edits) to these agents by name: [researcher] for research across several sources, [summarizer] for long documents, [bulk-worker] for repetitive batch work, [verifier] before drafts or numbers are sent or acted on. Use a general-purpose subagent only when none of them fits, and set its model to Sonnet, because it otherwise runs on this session's model. Run independent subtasks in parallel. Don't delegate when explaining the task costs more than doing it. A subagent sees none of this conversation and returns only a final message, so give it full context and tell it what to report back: findings, evidence and sources in a short brief, not raw output. Keep planning, synthesis and final drafting in the main conversation.

Don't open with "When delegating". That makes the whole rule depend on a decision Claude may never make. The list of subtasks is what starts the delegation, and the agent names say where it goes.

**Model and effort per call.** In Claude Code, Claude can set a subagent's model on each call, and since v2.1.292 its effort too, when an instruction names a level ([docs](https://code.claude.com/docs/en/sub-agents#choose-an-effort-level)). So name the level, as above. "Scale effort to difficulty" gives Claude nothing to act on. I have not tested the effort setting in Cowork.

## Why the instruction alone may not be enough

A subagent with no pinned model runs on the session's model. If someone works on Opus, so do their unpinned subagents, and the instruction relies on Claude remembering to set Sonnet every time. A definition with the model in it doesn't rely on that. Two ways to give one to everyone:

- **A plugin, for Cowork and Claude Code.** Put the agent files in a plugin's `agents/` folder and add the plugin to your organization's marketplace. Set it to "Installed by default" or "Required" under **Organization settings > Plugins & skills**. It then also installs in Claude Code for people who sign in with their Claude account. A plugin's hooks and MCP servers run on their computers, so read them first. ([Manage plugins for your organization](https://support.claude.com/en/articles/13837433-manage-plugins-for-your-organization), read 2026-12-30.)
- **Managed subagents, for Claude Code only.** Put the same files in `.claude/agents/` inside the [managed settings directory](https://code.claude.com/docs/en/managed-settings#delivery-mechanisms). They override project and user agents with the same name.

This repository's [`for-claude-code/agents/`](../for-claude-code/agents) has nine files you can start from, and [`agent-template.md`](agent-template.md) explains each field. To give people only the agents, copy those files into a plugin of your own. The full `cross-model-delegation` plugin also holds wrappers that need the Codex, Antigravity and Grok CLIs and a login for each.

## Check it before you announce it

Set the model to Opus in Cowork, ask for research across several sources, then look at the usage to see whether the subagents ran on Sonnet. In Claude Code, `/tasks` shows the model and effort beside each running subagent. It takes about two minutes.
