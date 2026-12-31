# Cross-Model Agent Delegation

Five plugins for Claude Code and Codex. They hand a task to another model family (Codex, Gemini, Grok, or Claude) and bring back the answer, let one chat run your other agent chats, stop an agent's riskiest commands before they run, and add a few things to Claude Code's prompt.

## Install

Each plugin installs on its own, with one command per app.

| Plugin | What it does | Claude Code | Codex |
|---|---|---|---|
| `cross-model-delegation` | Hands a task to Codex, Gemini, Grok, or your second Claude login, and reads the answer back | `claude plugin install cross-model-delegation --marketplace alectivism/cross-model-agent-delegation` | `codex plugin marketplace add alectivism/cross-model-agent-delegation && codex plugin add cross-model-delegation@cross-model-agent-delegation` |
| `delegate-to-claude` | Hands a task from Codex to Claude Code, and reads the answer back | `claude plugin install delegate-to-claude --marketplace alectivism/cross-model-agent-delegation` | `codex plugin marketplace add alectivism/cross-model-agent-delegation && codex plugin add delegate-to-claude@cross-model-agent-delegation` |
| `agent-guards` | Checks each shell command and file read before it runs: secrets, deletes, process kills, pushes, huge reads | `claude plugin install agent-guards --marketplace alectivism/cross-model-agent-delegation` | `codex plugin marketplace add alectivism/cross-model-agent-delegation && codex plugin add agent-guards@cross-model-agent-delegation` |
| `chat-orchestrator` | One chat that keeps your questions, rules and running work on disk, and opens, messages and closes other agent chats | `claude plugin install chat-orchestrator --marketplace alectivism/cross-model-agent-delegation` | `codex plugin marketplace add alectivism/cross-model-agent-delegation && codex plugin add chat-orchestrator@cross-model-agent-delegation` |
| `prompt-extras` | Keeps your last reply through a compaction, shows running background commands and pasted pictures above the prompt | `claude plugin install prompt-extras --marketplace alectivism/cross-model-agent-delegation` | Claude Code only |

- The one-line Claude Code form needs Claude Code 2.1.275 or later. Inside a session, the same install is `/plugin install <plugin> --marketplace alectivism/cross-model-agent-delegation`.
- Start a new session afterwards. A running session doesn't load a plugin installed after it started.
- In Codex, `agent-guards` hooks run only after you open `/hooks` and trust them.
- One skill, in any agent that reads skills: `npx skills add alectivism/cross-model-agent-delegation --skill <name>`. This copies the skill's folder only: no hooks, agents or panes. The skills are `cross-model-delegation`, `claude-accounts`, `session-control`, `delegate-to-claude`, `orchestrator`, `agent-chats`, `home-chat`, and `handoff`. `agent-guards` and `prompt-extras` are hooks, so they come only as plugins.

Update and remove:

```bash
claude plugin update <plugin>@cross-model-agent-delegation        # then start a new session
claude plugin uninstall <plugin>@cross-model-agent-delegation

codex plugin marketplace upgrade cross-model-agent-delegation && codex plugin add <plugin>@cross-model-agent-delegation
codex plugin remove <plugin>@cross-model-agent-delegation
```

## Which one do I want

- **You use Claude Code and also pay for ChatGPT, Google AI Pro or Ultra, or SuperGrok:** `cross-model-delegation`. Claude keeps the plan and the final word; reviews, long reads and bulk edits go to the other plan.
- **You use Codex and also pay for Claude:** `delegate-to-claude`.
- **You keep losing track of several chats:** `chat-orchestrator`. Its `home-chat` skill answers "what's waiting on me?" for your Claude Code chats with no setup. On a Mac with cmux, its `agent-chats` skill also lets one chat open and close the others.
- **You let an agent run shell commands and want a check before `rm -r`, `pkill` or `cat .env`:** `agent-guards`.
- **Compactions lose Claude's last answer, or you want to see your background commands:** `prompt-extras`.

## What each needs, runs, sends, and writes

| Plugin | Needs | Runs by itself | Sends | Writes |
|---|---|---|---|---|
| `cross-model-delegation` | `python3` 3.9+, macOS or Linux, and at least one of: the Codex CLI on a ChatGPT plan (plus `jq`), the Antigravity CLI (`agy`) on Google AI Pro or Ultra, Grok Build (`grok`) on SuperGrok. A second Claude login for `alt-run.sh`. cmux on macOS for `session-control`. Claude Code 2.1.287+ for `/jobs` | Only the `/jobs` pane, which lists delegated runs every 4 seconds while it is open | Your prompt and the files the worker reads, to OpenAI, Google, xAI or Anthropic, under your own login | Answers in temp files only you can read, run records in `~/.claude/delegated-jobs`, caches in `~/.cache/cross-model-delegation`. Codex `implement` and agy with `-C` can edit the folder you name |
| `delegate-to-claude` | Claude Code signed in, `python3` | Nothing | Your prompt and the files the worker opens, to Anthropic | Answers in temp files. `implement` and `--write` edit the folder you name |
| `agent-guards` | `python3` 3.9+ | A check before each shell command and file read; `mask_secrets`, when on, after each tool | Nothing | Nothing, unless you add a settings file |
| `chat-orchestrator` | `python3` 3.9+ for the scripts. `handoff` needs nothing. `agent-chats` needs macOS with cmux 0.65+. `gh` for pull request checks | Nothing | Nothing over the network except `gh` asking GitHub about pull requests you named. Messages to other chats go through cmux on your Mac | `~/.claude/state/orchestrator/`, `~/.local/state/agent-chats/`, `~/.claude/home-chat.json`, `HANDOFF.md` in your projects |
| `prompt-extras` | Claude Code 2.1.337+, `python3` 3.9+ and `ps`. macOS for the paste editor | Watches the process list every 4 seconds while a background command runs | Nothing | Nothing |

**What can type into other chats:** `agent-chats` (in `chat-orchestrator`) opens new agent chats in cmux tabs and types messages into chats running in other tabs. `session-control` (in `cross-model-delegation`) types slash commands into its own Claude Code pane only, and only while that Claude is idle and nobody is typing. `home-chat` passes your answers to other Claude Code chats with `SendMessage`. Nothing else here types into a terminal.

**Permission prompts stay on:** Nothing in this repo turns off an agent's permission prompts or sandbox; `scripts/validate.py` refuses a commit that adds a flag for it. Two things do act without asking, inside a folder you name: `implement` and `--write` workers edit files there, and agy with `-C` can run commands there.

Each plugin's README has the detail, script by script: [cross-model-delegation](for-claude-code/README.md), [delegate-to-claude](for-codex/README.md), [agent-guards](guards/README.md), [chat-orchestrator](chat-orchestrator/README.md), [prompt-extras](prompt-extras/README.md).

Tested on 2026-12-30 with Claude Code 2.1.358, codex-cli 0.180.0, agy 1.6.6, grok 2.0.31 and cmux 0.65.2.

## Delegation: models, prices, and when it pays

The two delegation plugins send work across model families. Claude picks a task class (`commit`, `implement`, `explore`, `ingest`, `review`, `hardest`, `prose`, plus `task`, `fast`, `image`, and `research` on Gemini and Grok), and a wrapper script picks the model, effort, sandbox and flags. The model classifies; the script owns every flag.

| From | Wrapper | Reaches | Runs on |
|---|---|---|---|
| Claude Code | `codex-run.sh` | GPT-6.2 Sol for everyday work, GPT-6.3 Astra for `review` and `hardest`, GPT-6 Luna for `commit`, resolved from Codex's live model list on each call | a ChatGPT plan; Astra uses 4x Sol's credits |
| Claude Code | `agy-run.sh` | Gemini 4 Neon (Medium) by default and on `review`, Neon High with `--escalate`; Gemini 4 Carbon only on `hardest` and an escalated `task`; Helium executes for the Orchestrator | Google AI Pro or Ultra |
| Claude Code | `grok-run.sh` | the newest Grok (Grok 4.7 on 2026-12-30), read-only, with web and X search on `research` | SuperGrok |
| Claude Code | `alt-run.sh` | your second Claude login | that login's plan |
| Codex | `claude-run.sh` | Haiku 5.5, Sonnet 5.6, Opus 5.6 | your Claude plan |

You don't type these. Ask in plain words and the skill routes:

- "Fix the flaky retry test": the fix happens locally, then a `review` call checks it from another family.
- "What does our webhook layer do?": an `explore` or `ingest` worker reads, and only its summary comes back.
- "Get a second opinion on this migration plan": a `review` call, framed as feedback.
- A 40-file mechanical refactor: fanned out to the cheapest tier, then put together by the main model.

Two reasons to run it. A subagent with no model set runs on the session's model, so an Opus session uses Opus for file searches unless something pins it; the wrappers pin the model per class. And Claude, ChatGPT, Google AI, and SuperGrok quotas are separate pools, so work that crosses over makes each last longer, and a model from another family catches errors two models from one family agree on.

`quota.py line` prints how much of each plan is left without a model call, such as `QUOTA claude 5h 42%/2h10m 7d 30%/4d2h H=0.96 OPEN | codex 7d 81%/3d4h H=0.42 TIGHT | ... | prefer=claude`. With `CODEX_QUOTA_GATE=1`, `codex-run.sh` sends nothing when the Codex week is on pace to run out. Classes, flags, and what each wrapper turns off: [for-claude-code/README.md](for-claude-code/README.md) and [for-codex/README.md](for-codex/README.md).

![One orchestrator, two pools of cheaper workers](assets/architecture.svg)

### Models and list prices

<!-- catalog:start -->

Generated from models/catalog.json on 2026-12-30.

| Provider | Model | Status | Role in this kit | API USD/1M tokens in / out | Released |
| --- | --- | --- | --- | --- | --- |
| anthropic | Claude Opus 5.6 (`claude-opus-5-6`) | adopted | claude-run.sh hardest, claude-run.sh review --escalate | [$4 / $20](https://platform.claude.com/docs/en/about-claude/pricing) (2026-12-30) · Standard uncached text rates. | 2026-12-21 |
| anthropic | Claude Sonnet 5.6 (`claude-sonnet-5-6`) | adopted | claude-run.sh implement, claude-run.sh explore, claude-run.sh review, claude-run.sh commit --escalate, claude-run.sh ingest --escalate | [$2 / $10](https://platform.claude.com/docs/en/about-claude/pricing) (2026-12-30) · Standard uncached text rates. | 2026-12-21 |
| anthropic | Claude Haiku 5.5 (`claude-haiku-5-5`) | adopted | claude-run.sh commit, claude-run.sh ingest | [$0.10 / $0.50](https://platform.claude.com/docs/en/about-claude/pricing) (2026-12-30) · Up to 100,000 input tokens. Above that threshold, rates are $0.50 / $2.50. | 2026-10-07 |
| google | Gemini 4 Neon (`gemini-4-neon`) | adopted | agy-run.sh prose, agy-run.sh review, agy-run.sh image, agy-run.sh task planner | [$3 / $15](https://aistudio.google.com/docs/pricing) (2026-12-30) · Standard uncached text rates. | 2026-11-18 |
| google | Gemini 4 Carbon (`gemini-4-carbon`) | adopted | agy-run.sh hardest, agy-run.sh task planner --escalate | [$4 / $20](https://aistudio.google.com/docs/pricing) (2026-12-30) · Standard uncached text rates. | 2026-11-10 |
| google | Gemini 4 Hydrogen (`gemini-4-hydrogen`) | adopted | agy-run.sh task executor (fallback) | [$1.50 / $7.50](https://aistudio.google.com/docs/pricing#gemini-4-hydrogen) (2026-12-30) · Standard uncached text rates. | 2026-11-12 |
| google | Gemini Helium (`gemini-helium`) | adopted | agy-run.sh fast, agy-run.sh task executor | [$1.50 / $7.50](https://aistudio.google.com/docs/pricing#gemini-helium) (2026-12-30) · Standard uncached text rates. | 2026-12-18 |
| google | Gemini Pro Orchestrator (Neon) (`gemini-pro-orchestrator-neon`) | adopted | agy-run.sh task | n/a | n/a |
| google | Gemini Pro Orchestrator (Carbon) (`gemini-pro-orchestrator`) | adopted | agy-run.sh task --escalate | n/a | n/a |
| openai | GPT-6.3 Astra (`gpt-6.3-astra`) | adopted | codex-run.sh review, codex-run.sh hardest, codex-run.sh implement --escalate, codex-run.sh explore --escalate, codex-run.sh ingest --escalate, codex-run.sh prose --escalate, Codex agent sol-reviewer | [$8 / $40](https://developers.openai.com/api/docs/pricing) (2026-12-30) · Standard rates for prompts up to 272,000 input tokens. | 2026-12-11 |
| openai | GPT-6.2 Sol (`gpt-6.2-sol`) | adopted | codex-run.sh implement, codex-run.sh explore, codex-run.sh ingest, codex-run.sh prose, Codex agent terra-ingest | [$2 / $10](https://developers.openai.com/api/docs/pricing) (2026-12-30) · Standard rates for prompts up to 272,000 input tokens. | 2026-11-17 |
| openai | GPT-6 Luna (`gpt-6-luna`) | adopted | codex-run.sh commit, Codex agent luna-leaf | [$0.10 / $0.50](https://developers.openai.com/api/docs/pricing) (2026-12-30) · Standard rates for prompts up to 272,000 input tokens. | 2026-09-22 |
| xai | Grok 4.7 (`grok-4.7`) | adopted | grok-run.sh review, grok-run.sh prose, grok-run.sh research, grok-run.sh task, grok-run.sh fast | [$2 / $6](https://docs.grok.com/developers/pricing) (2026-12-30) · Below 200,000 input tokens. Long-context rates are $4 / $12. | 2026-09-21 |
| anthropic | Claude Fable 5.2 (`claude-fable-5-2`) | candidate | n/a | [$8 / $40](https://platform.claude.com/docs/en/about-claude/pricing) (2026-12-30) · Standard uncached text rates. | 2026-11-09 |
| openai | GPT-6.1 Terra (`gpt-6.1-terra`) | candidate | n/a | [$1 / $5](https://developers.openai.com/api/docs/pricing) (2026-12-30) · Standard rates for prompts up to 272,000 input tokens. | 2026-10-26 |
| xai | `grok-4.7-build-fast` | candidate | n/a | n/a | n/a |

<!-- catalog:end -->

### Cost per task (independent benchmarks)

List price per token says little about what a task costs, because models differ in how many tokens they spend; Lukas Schwab's [Don't Pay Claude API Rates](https://lukasschwab.me/blog/gen/dont-pay-claude-api-rates.html) (2026-12-15) makes the case with linear cost-per-task charts. The tables below come from the same catalog as the price table, one table per benchmark and version, because each source counts cost differently: Artificial Analysis averages over the tasks in its index, and Vals averages over Terminal-Bench tests at one setting per model. Compare rows within a table, never across tables. Both price tokens at API list rates; on a subscription you pay in quota instead. Artificial Analysis prints the top effort level in each model page's text; the other levels come from the chart data on the same page.

<!-- catalog:scores:start -->

Generated from models/catalog.json on 2026-12-30.

### Artificial Analysis Intelligence Index v5.1.1

| Model | Effort | Score | Cost | Harness | Source date |
| --- | --- | --- | --- | --- | --- |
| Claude Opus 5.6 (`claude-opus-5-6`) | low | 59 index points | $1.44 per task | n/a | [2026-12-30](https://artificialanalysis.ai/models/claude-opus-5-6) |
| Claude Opus 5.6 (`claude-opus-5-6`) | medium | 59 index points | $1.62 per task | n/a | [2026-12-30](https://artificialanalysis.ai/models/claude-opus-5-6) |
| Claude Opus 5.6 (`claude-opus-5-6`) | high | 61 index points | $2.20 per task | n/a | [2026-12-30](https://artificialanalysis.ai/models/claude-opus-5-6) |
| Claude Opus 5.6 (`claude-opus-5-6`) | xhigh | 62 index points | $3.48 per task | n/a | [2026-12-30](https://artificialanalysis.ai/models/claude-opus-5-6) |
| Claude Opus 5.6 (`claude-opus-5-6`) | max | 65 index points | $11.54 per task | n/a | [2026-12-30](https://artificialanalysis.ai/models/claude-opus-5-6) |
| Claude Sonnet 5.6 (`claude-sonnet-5-6`) | low | 46 index points | $0.56 per task | n/a | [2026-12-30](https://artificialanalysis.ai/models/claude-sonnet-5-6) |
| Claude Sonnet 5.6 (`claude-sonnet-5-6`) | medium | 49 index points | $0.74 per task | n/a | [2026-12-30](https://artificialanalysis.ai/models/claude-sonnet-5-6) |
| Claude Sonnet 5.6 (`claude-sonnet-5-6`) | high | 54 index points | $1.42 per task | n/a | [2026-12-30](https://artificialanalysis.ai/models/claude-sonnet-5-6) |
| Claude Sonnet 5.6 (`claude-sonnet-5-6`) | xhigh | 57 index points | $2.84 per task | n/a | [2026-12-30](https://artificialanalysis.ai/models/claude-sonnet-5-6) |
| Claude Sonnet 5.6 (`claude-sonnet-5-6`) | max | 59 index points | $7.96 per task | n/a | [2026-12-30](https://artificialanalysis.ai/models/claude-sonnet-5-6) |
| Claude Haiku 5.5 (`claude-haiku-5-5`) | low | 17 index points | $0.18 per task | n/a | [2026-12-30](https://artificialanalysis.ai/models/claude-haiku-5-5) |
| Claude Haiku 5.5 (`claude-haiku-5-5`) | medium | 22 index points | $0.46 per task | n/a | [2026-12-30](https://artificialanalysis.ai/models/claude-haiku-5-5) |
| Claude Haiku 5.5 (`claude-haiku-5-5`) | max | 34 index points | $2.28 per task | n/a | [2026-12-30](https://artificialanalysis.ai/models/claude-haiku-5-5) |
| Gemini 4 Neon (`gemini-4-neon`) | medium | 51 index points | $3.58 per task | n/a | [2026-12-30](https://artificialanalysis.ai/models/gemini-4-neon) |
| Gemini 4 Neon (`gemini-4-neon`) | high | 57 index points | $4.36 per task | n/a | [2026-12-30](https://artificialanalysis.ai/models/gemini-4-neon) |
| Gemini 4 Neon (`gemini-4-neon`) | xhigh | 59 index points | $10.81 per task | n/a | [2026-12-30](https://artificialanalysis.ai/models/gemini-4-neon) |
| Gemini 4 Carbon (`gemini-4-carbon`) | high | 55 index points | $8.75 per task | n/a | [2026-12-30](https://artificialanalysis.ai/models/gemini-4-carbon) |
| Gemini 4 Hydrogen (`gemini-4-hydrogen`) | high | 47 index points | $2.19 per task | n/a | [2026-12-30](https://artificialanalysis.ai/models/gemini-4-hydrogen) |
| Gemini Helium (`gemini-helium`) | low | 25 index points | $0.27 per task | n/a | [2026-12-30](https://artificialanalysis.ai/models/gemini-helium) |
| Gemini Helium (`gemini-helium`) | medium | 40 index points | $0.91 per task | n/a | [2026-12-30](https://artificialanalysis.ai/models/gemini-helium) |
| Gemini Helium (`gemini-helium`) | high | 50 index points | $2.25 per task | n/a | [2026-12-30](https://artificialanalysis.ai/models/gemini-helium) |
| GPT-6.3 Astra (`gpt-6.3-astra`) | low | 39 index points | $0.41 per task | n/a | [2026-12-30](https://artificialanalysis.ai/models/gpt-6-3-astra) |
| GPT-6.3 Astra (`gpt-6.3-astra`) | medium | 54 index points | $1.20 per task | n/a | [2026-12-30](https://artificialanalysis.ai/models/gpt-6-3-astra) |
| GPT-6.3 Astra (`gpt-6.3-astra`) | high | 58 index points | $2.39 per task | n/a | [2026-12-30](https://artificialanalysis.ai/models/gpt-6-3-astra) |
| GPT-6.3 Astra (`gpt-6.3-astra`) | xhigh | 59 index points | $3.38 per task | n/a | [2026-12-30](https://artificialanalysis.ai/models/gpt-6-3-astra) |
| GPT-6.3 Astra (`gpt-6.3-astra`) | max | 61 index points | $8.71 per task | n/a | [2026-12-30](https://artificialanalysis.ai/models/gpt-6-3-astra) |
| GPT-6.2 Sol (`gpt-6.2-sol`) | low | 36 index points | $0.22 per task | n/a | [2026-12-30](https://artificialanalysis.ai/models/gpt-6-2-sol) |
| GPT-6.2 Sol (`gpt-6.2-sol`) | medium | 48 index points | $0.47 per task | n/a | [2026-12-30](https://artificialanalysis.ai/models/gpt-6-2-sol) |
| GPT-6.2 Sol (`gpt-6.2-sol`) | high | 51 index points | $0.65 per task | n/a | [2026-12-30](https://artificialanalysis.ai/models/gpt-6-2-sol) |
| GPT-6.2 Sol (`gpt-6.2-sol`) | xhigh | 52 index points | $0.73 per task | n/a | [2026-12-30](https://artificialanalysis.ai/models/gpt-6-2-sol) |
| GPT-6.2 Sol (`gpt-6.2-sol`) | max | 54 index points | $1.14 per task | n/a | [2026-12-30](https://artificialanalysis.ai/models/gpt-6-2-sol) |
| GPT-6 Luna (`gpt-6-luna`) | low | 9 index points | $0.005 per task | n/a | [2026-12-30](https://artificialanalysis.ai/models/gpt-6-luna) |
| GPT-6 Luna (`gpt-6-luna`) | max | 24 index points | $0.27 per task | n/a | [2026-12-30](https://artificialanalysis.ai/models/gpt-6-luna) |
| Grok 4.7 (`grok-4.7`) | low | 28 index points | $4.38 per task | n/a | [2026-12-30](https://artificialanalysis.ai/models/grok-4-7) |
| Grok 4.7 (`grok-4.7`) | high | 34 index points | $13.13 per task | n/a | [2026-12-30](https://artificialanalysis.ai/models/grok-4-7) |
| Grok 4.7 (`grok-4.7`) | xhigh | 34 index points | $16.07 per task | n/a | [2026-12-30](https://artificialanalysis.ai/models/grok-4-7) |
| Claude Fable 5.2 (`claude-fable-5-2`) | high | 58 index points | $11 per task | n/a | [2026-12-30](https://artificialanalysis.ai/models/claude-fable-5-2) |
| Claude Fable 5.2 (`claude-fable-5-2`) | max | 62 index points | $32.67 per task | n/a | [2026-12-30](https://artificialanalysis.ai/models/claude-fable-5-2) |

### Vals Terminal-Bench 4.1

| Model | Effort | Score | Cost | Harness | Source date |
| --- | --- | --- | --- | --- | --- |
| Claude Opus 5.6 (`claude-opus-5-6`) | n/a | 67.17% | $2.56 per test | mini-swe-agent (avg@3) | [2026-12-30](https://www.vals.ai/benchmarks/terminal-bench-4-1) |
| Claude Sonnet 5.6 (`claude-sonnet-5-6`) | n/a | 62.63% | $1.85 per test | mini-swe-agent (avg@3) | [2026-12-30](https://www.vals.ai/benchmarks/terminal-bench-4-1) |
| Claude Haiku 5.5 (`claude-haiku-5-5`) | n/a | 35.86% | $3.12 per test | mini-swe-agent (avg@3) | [2026-12-30](https://www.vals.ai/benchmarks/terminal-bench-4-1) |
| Gemini 4 Neon (`gemini-4-neon`) | n/a | 63.64% | $6.42 per test | mini-swe-agent (avg@3) | [2026-12-30](https://www.vals.ai/benchmarks/terminal-bench-4-1) |
| Gemini 4 Carbon (`gemini-4-carbon`) | n/a | 64.14% | $7.45 per test | mini-swe-agent (avg@3) | [2026-12-30](https://www.vals.ai/benchmarks/terminal-bench-4-1) |
| Gemini 4 Hydrogen (`gemini-4-hydrogen`) | n/a | 53.53% | $7.56 per test | mini-swe-agent (avg@3) | [2026-12-30](https://www.vals.ai/benchmarks/terminal-bench-4-1) |
| Gemini Helium (`gemini-helium`) | n/a | 46.97% | $1.27 per test | mini-swe-agent (avg@3) | [2026-12-30](https://www.vals.ai/benchmarks/terminal-bench-4-1) |
| GPT-6.3 Astra (`gpt-6.3-astra`) | n/a | 71.72% | $5.53 per test | mini-swe-agent (avg@3) | [2026-12-30](https://www.vals.ai/benchmarks/terminal-bench-4-1) |
| GPT-6.2 Sol (`gpt-6.2-sol`) | n/a | 58.08% | $1.13 per test | mini-swe-agent (avg@3) | [2026-12-30](https://www.vals.ai/benchmarks/terminal-bench-4-1) |
| Claude Fable 5.2 (`claude-fable-5-2`) | n/a | 66.16% | $14.56 per test | mini-swe-agent (avg@3) | [2026-12-30](https://www.vals.ai/benchmarks/terminal-bench-4-1) |
| GPT-6.1 Terra (`gpt-6.1-terra`) | n/a | 51.01% | $2.16 per test | mini-swe-agent (avg@3) | [2026-12-30](https://www.vals.ai/benchmarks/terminal-bench-4-1) |

<!-- catalog:scores:end -->

What this means for routing (read 2026-12-30):

- **Opus 5.6 changed the math for a Claude session:** At low effort it scores 59 on the Intelligence Index for $1.44 a task. Sonnet 5.6 at high effort costs the same ($1.42) and scores 54. Opus 5.5 at medium scored 45 for $2.91. Before you add workers to save money, try your main model at lower effort.
- **Sol is the low-cost worker:** GPT-6.2 Sol at medium scores 48 for $0.47 a task; Sonnet 5.6 at medium scores 49 for $0.74. On Terminal-Bench 4.1 Sol solves 58.08% for $1.13 a test, against 62.63% for $1.85 (Sonnet 5.6) and 67.17% for $2.56 (Opus 5.6). That is why the everyday Codex classes run on Sol.
- **Astra is a second opinion, not a saving:** GPT-6.3 Astra leads Terminal-Bench 4.1 at 71.72%, about 4.5 points above Opus 5.6, for 2.2 times the cost ($5.53 against $2.56). On the Intelligence Index it trails Opus 5.6: 58 for $2.39 at high effort, against 61 for $2.20. The kit uses it for `review` and `hardest` because a different model family makes different mistakes, and everyday classes reach it only through `--escalate`.
- **Raise effort before you change models, and stop before max:** Sol at max (54 for $1.14) matches Astra at medium (54 for $1.20). Opus 5.6 at max costs eight times what it costs at low, for 6 more points.
- **A cheaper token can cost more per task:** Haiku 5.5 costs a twentieth of Sol per token (on prompts up to 100,000 tokens). At medium effort it costs the same per Intelligence Index task ($0.46 against $0.47) and scores 22 to Sol's 48. On Terminal-Bench it spent $3.12 a test to Sol's $1.13 and solved 35.86%. Give Haiku and Luna short mechanical jobs with a clear rule, not open-ended ones.
- **Gemini and Grok earn their place in other ways:** Gemini 4 Neon solves 63.64% of Terminal-Bench for $6.42 a test, 2.5 times Opus 5.6's cost for a lower score. Carbon at high effort scores 55 on the index for $8.75 a task, below Neon at high (57 for $4.36), so the kit uses it only on `hardest` and to plan an escalated `task`. Grok 4.7 scores 34 for $13.13 at high effort. Use them for an opinion from another family, for writing critique and images (Gemini), for live X search (Grok), and because each runs on a subscription of its own.
- **General benchmarks don't settle a specific job:** A small test on the job's real inputs can reverse an index ranking, so run one before you move a task to a cheaper model.

### When delegation pays (the evidence)

This kit uses the orchestrator-worker pattern: a strong model plans and hands out work, workers run to completion, and only summaries come back. Anthropic's [cost and intelligence guide](https://platform.claude.com/docs/en/about-claude/models/optimizing-for-cost-and-intelligence) (read 2026-12-30) is the most careful public measurement of when that pays. In its tests delegation came out ahead in only two situations:

- **Work larger than one context window:** Searching about 22 million tokens (14 Python packages, 130 planted defects), Opus 5.5 with Sonnet 5.5 subagents cost $139 a run. Opus 5.5 alone at its default effort, one session per part, cost $200. They scored about the same (F1 0.831 and 0.827), so delegating saved about a third. Haiku 5.5 subagents cut the cost to $47 and the score to 0.677.
- **Routine work with an occasional expensive run:** On 10 easy BrowseComp problems, Fable 5 with one Sonnet 5 worker cost about half as much as Fable 5 alone on average ($6.45 against $11.99) and about a third as much at the 90th percentile ($12 against $33). These are earlier models, and only problems the pair had answered correctly every time.

It did not pay elsewhere:

- **One dependent chain, or work that fits in one context:** the orchestrator's model alone at lower effort came out ahead in every case Anthropic measured, on earlier models. On the full BrowseComp set, Fable 5 alone reached the pair's accuracy for 22% to 30% less.
- **Haiku workers on coding tasks:** they cut Opus 5.5's cost per attempt by 32% and its pass rate by about 4 points, about what you get by lowering effort on some of the tasks.
- **A cheaper model that consults a stronger one (the advisor pattern):** Opus 5.5 with a Fable 5.1 advisor scored 1.7 points higher for about 2.1 times the cost, "at the edge of run-to-run noise".

None of these runs used Opus 5.6 or Sonnet 5.6. The tables above suggest the gap has narrowed: Sonnet 5.6 at high effort costs as much per task as Opus 5.6 at low. The reasons to delegate that don't depend on that gap are keeping bulk reading out of the main context, running independent parts at the same time, getting a review from another model family, and spreading work over subscriptions you already pay for.

So the kit routes by class instead of delegating everything: bulky, parallel, read-heavy work (`explore`, `ingest`, multi-file `implement`) goes out; a single hard reasoning chain stays with the orchestrator or goes to one `hardest` call. It extends Anthropic's setup in two ways: the worker pool spans four model families (Claude, GPT, Gemini, and Grok), and routing is fixed in code (pinned definitions and a script that owns the flags) instead of left to the orchestrator's judgment on each spawn.

**Token economics:** The orchestrator re-reads its whole conversation every turn, including after each worker returns. Delegation pays when it controls what enters that transcript: a worker spends its tokens in a context that is thrown away and hands back a short brief, so 50k tokens of search noise become 500 tokens of summary. Two costs to respect. Every worker loads its own system prompt and tool definitions, so a task you could do in one call costs more when you delegate it (Anthropic puts agent teams at about [7x the tokens of a standard session](https://code.claude.com/docs/en/costs#manage-agent-team-costs) when teammates run in plan mode). And each layer knows only what its parent passed down; Claude Code allows three layers of subagents by default, and more than two rarely helps. Fan out when the work is exploratory and bulky, stay inline when it's small, and stop at one orchestrator-to-worker layer unless the middle layer compresses (a researcher fanning out per-source readers).

### Failures found in use

Much of this was built by fixing failures found in use (first verified July 2026 on codex-cli 0.144.1 and Claude Code 2.1.x):

- `-c 'mcp_servers={}'` is a no-op (TOML table overrides merge), so the popular "disable MCP for speed" advice never worked; the real switch is `--ignore-user-config`.
- Codex's config default model is whatever the desktop app last wrote, so anything relying on it drifts silently.
- Sessions whose parent model uses multi-agent v2 (Astra, Sol, Terra) get spawn tools that hide `model`/`reasoning_effort` ([openai/codex#31814](https://github.com/openai/codex/issues/31814)), silently running every subagent on the parent model; two feature flags restore them.
- `codex exec` hangs on piped stdin in background runs; piping its stdout through `tail` silently truncates findings.
- A Claude Code subagent with no model set runs on the session's model, so ad-hoc spawns from an Opus session use Opus for mechanical work.

The Claude-side list (aliases that billed the wrong model, `--bare`, variadic flags that swallow the prompt) is in [for-codex/README.md](for-codex/README.md#what-the-claude-side-cost-to-get-right).

### Claude-side subagents: how model and effort pinning works

Checked against the [subagents docs](https://code.claude.com/docs/en/sub-agents) on 2026-12-30:

- **What a definition can pin:** `model:` takes `sonnet`, `opus`, `haiku`, `fable`, a full model ID, or `inherit`. `effort:` takes `low`, `medium`, `high`, `xhigh`, or `max`.
- **Which model wins, in order:** the `model` passed on the Agent call, the definition's `model` (including `inherit`), the `CLAUDE_CODE_SUBAGENT_MODEL` variable, then the model of whatever started the subagent. An alias stays on the parent's version when both are in the same family: `model: opus` in a session on an older Opus runs that older Opus. Use a full ID to avoid that.
- **Both can be set per call:** The Agent tool has long taken a `model` alias. Since v2.1.292 it also takes `effort`, and Claude passes it when you, or instructions such as CLAUDE.md or a skill, ask for a level. So write "run reviews at high effort", not "scale effort to difficulty". The `CLAUDE_CODE_EFFORT_LEVEL` variable overrides both the call and the definition.
- **With no effort set:** a subagent on the session's model runs at the session's level. On another model that level doesn't apply. A nested subagent takes the level set for the one that started it, and `CLAUDE_CODE_SUBAGENT_EFFORT` sets a default for the rest.
- **Why pin in definitions anyway:** a definition works without anyone remembering to ask. That is why this kit ships named agents.
- **One model for everything:** `CLAUDE_CODE_SUBAGENT_MODEL_FORCE=1` with `CLAUDE_CODE_SUBAGENT_MODEL` (v2.1.257+) puts nearly every subagent on that model, whatever a call or definition says. Without the force variable, the setting is only a fallback and doesn't move Explore or Plan.
- **Built-ins differ:** Plan and `general-purpose` run on the parent's model by default. So does Explore, except that under a Fable parent it runs on Opus with a Claude subscription, a Console account or an LLM gateway, and stays on Fable on Bedrock, Google Cloud and Foundry. A fork always runs on its parent's model. `claude-code-guide` and `web-fetch` run on Haiku. So an Opus session that starts a researcher with no model set runs it on Opus. The templates in `for-claude-code/agents/` exist to prevent that.
- **Put the return format in the definition:** A subagent's report joins the main conversation and is re-read on every later turn, so a worker that returns raw output costs you for the rest of the session. Every template here says what its final message must contain.
- **Where definitions live, highest priority first:** managed settings, the `--agents` flag, `.claude/agents/`, `~/.claude/agents/`, then a plugin's `agents/` folder. Plugin agents ignore `hooks`, `mcpServers`, `permissionMode` and `initialPrompt`. On Team and Enterprise plans, a plugin that an owner marks "Installed by default" or "Required" also installs in Claude Code for people who sign in with their Claude account ([admin docs](https://support.claude.com/en/articles/13837433-manage-plugins-for-your-organization)).

The templates and their pins: [for-claude-code/README.md](for-claude-code/README.md#agent-templates). To write your own, start from [`docs/agent-template.md`](docs/agent-template.md).

### Rules for your CLAUDE.md and AGENTS.md

The skills load when a task calls for them. To make delegation the default instead of something you ask for, add the routing rules in [`docs/claude-md-snippet.md`](docs/claude-md-snippet.md) to your `CLAUDE.md`. [`docs/claude-md-rules.md`](docs/claude-md-rules.md) holds general working rules (how replies read, when to ask, verification, destructive commands), with the same rules worded for Codex in [`docs/agents-md-rules.md`](docs/agents-md-rules.md) and for Antigravity in [`docs/gemini-md-rules.md`](docs/gemini-md-rules.md); the three are generated from one source. Team and Enterprise owners: [`docs/org-instructions-cowork.md`](docs/org-instructions-cowork.md) is a paste-ready organization instruction that carries a lighter version of the policy to every member across Chat, Cowork and Code, and says why an instruction alone isn't enough.

### Design principles

1. The model classifies; code owns the flags. Determinism comes from shrinking the judgment surface to one enum.
2. Pin the model in the definition, because the orchestrator forgets and inheritance is silent.
3. Bake the return format into the worker, because its report is re-read on every later turn.
4. Delegate for compression, not for tidiness. If the work is small, inline is cheaper than a spawn.
5. Review across families. Two models from one family agree on the same mistakes.

These sit in four layers: rules in CLAUDE.md (always in context, a nudge), the skill (loaded on demand, holds the scripts), agent definitions and TOML roles (pin model and effort), and the optional guard hooks `codex-guard.sh` and `claude-guard.sh` (block a raw `codex exec` or `claude -p`, with `CODEX_RAW=1` or `CLAUDE_RAW=1` to let one through). A model reading a rule is compliance; a script owning the flags is determinism.

### Caveats

Codex model slugs are resolved from the live catalog, but the Gemini class models in `agy-run.sh`, the Grok fallback in `grok-models.py`, the fallback constants in `codex-models.sh`, the pinned Claude IDs in `claude-run.sh`, the prices and benchmark figures above (each row carries the date it was read), and behaviors like #31814 are point-in-time; re-check them after a CLI updates. `codex features list` and `codex mcp list` show what Codex loaded. Don't trust a model's report of its own tool schema: in testing here it was wrong in both directions. Check with `--json` events or an A/B test.

## Upgrading from 3.x to 4.0.0

For people who have `cross-model-delegation` 3.x or `delegate-to-claude` 2.0.x installed. Update with the commands under [Install](#install), then start a new session.

**What you must do:**

1. **If you named `content-writer` anywhere** (CLAUDE.md, a brief, a skill), change it: that agent is gone. If you copied it into `~/.claude/agents/`, the copy stays there until you delete it. `_template.md` moved to [`docs/agent-template.md`](docs/agent-template.md).
2. **If you registered `codex-guard.sh` from the plugin's install folder,** the path holds the version (`.../cross-model-delegation/<version>/skills/...`). Change it to `4.0.0`.
3. **If you resume a Claude session from another account** with `alt-run.sh --resume` or `claude-run.sh --resume`, add `--allow-account-switch`. Claude Code refuses to resume a session another account started, and the flag sends the whole conversation to the account that resumes it.
4. **If you run `agent-guards` in agy** and installed 1.0.0, run `python3 guards/install/agy.py install` again after updating the clone. It adds the hook that `mask_secrets` needs.
5. **In Codex,** open `/hooks` and trust `agent-guards` again: Codex asks after every update that changes a script.

**What changed on its own:**

- **Gemini `review` runs Neon Medium**, not Neon High, and `--escalate` on `review` and `image` goes to Neon High, not Carbon. Carbon now runs only on `hardest` and as the planner of an escalated `task`.
- **agy runs on an agent the wrapper defines for each call,** so your own agy rules, skills, plugins and MCP servers don't load. Without `-C` it can only read and search the web; with `-C` it has a shell and can edit that folder.
- **Claude runs stop at $20 of API-price usage:** `claude-run.sh` and `alt-run.sh` now take `--budget` (default `$CLAUDE_RUN_BUDGET_USD`, else 20). A subscription isn't billed for it; it ends a runaway run. `alt-run.sh` starts with no MCP servers when its working folder is a temp folder (`--mcp all` to change that).
- **New in `claude-run.sh`:** `--login` runs on a second Claude login, and `--no-tools` gives a worker no tools, for a prompt that holds text from strangers. The six classes are unchanged. Inside Codex's own sandbox it reports `Not logged in`; Codex asks to run it outside.
- **New runner agents:** `codex-runner`, `agy-runner`, `grok-runner`, and `claude-runner` show a delegated run as a subagent you can open. `red-teamer` is a new template.
- **`/jobs`** opens a side pane of delegated runs (Claude Code 2.1.287 or newer). `delegated-jobs.py` starts, waits for, and lists them.
- **`quota.py`** reports what is left of each plan, and `CODEX_QUOTA_GATE=1` makes `codex-run.sh` refuse when the Codex week is running out.
- **`doctor.sh`** ("run the delegation doctor") says which CLIs are installed and signed in.
- **`codex-run.sh`:** read-only runs work outside a git repository, and `--standard` undoes `CODEX_PRIORITY=1` for one call.
- **Grok `research` exits 1** when the run had no search tool, and says so in OUT.
- **`session-control`** types only while its own Claude is in front, idle, and untouched, stops when it can't be sure, and takes `compact --then "/command"` to run one more command after a compaction.
- **[`docs/claude-md-snippet.md`](docs/claude-md-snippet.md) was rewritten:** If you pasted the old one into CLAUDE.md, compare them.

Upgrading from 2.x: the Claude Code plugin was renamed from `delegate-to-codex` to `cross-model-delegation` in 3.0.0. Uninstall the old plugin (or remove `~/.claude/skills/delegate-to-codex`) and install the new one.

## Repo layout

```
for-claude-code/            cross-model-delegation plugin
  skills/cross-model-delegation/   codex-run.sh, agy-run.sh, grok-run.sh, delegated-jobs.py, quota.py, doctor.sh,
                                   codex-models.sh, grok-models.py, codex-guard.sh
  skills/claude-accounts/          second Claude login: setup.sh, claude-alt.sh, alt-run.sh, accounts.py
  skills/session-control/          session_ctl.py, ctx-hint.py
  agents/                          runner agents and model-pinned templates
  hooks/                           the /jobs pane
for-codex/                  delegate-to-claude plugin: claude-run.sh, claude-guard.sh, Codex agent roles
guards/                     agent-guards plugin: six checks, mask_secrets, hooks for Claude Code and Codex, agy installer
chat-orchestrator/          chat-orchestrator plugin: orchestrator, agent-chats, home-chat, handoff
prompt-extras/              prompt-extras plugin
models/                     catalog.json behind the price and benchmark tables
docs/                       CLAUDE.md, AGENTS.md and GEMINI.md rules, agent template, org instruction
scripts/                    validate.py, run_tests.py, test_installs.py
```

The repo kept its first name. It began as delegation between Claude Code and Codex, and now also holds the guards, the orchestrator and the prompt extras.

## Related

The [Claude Code Playbook](https://www.alecfoster.com/tools/claude-code-playbook) ([repo](https://github.com/alectivism/claude-code-playbook)) is the wider setup this kit came out of: MCP strategy, subagent pinning, hooks, security, and 37 dated lessons.

## Security

[SECURITY.md](SECURITY.md) lists what the scripts do to your machine and how to report a vulnerability.

## License

MIT
