# Cross-Model Agent Delegation

Delegation between [Claude Code](https://code.claude.com) and the [OpenAI Codex CLI](https://developers.openai.com/codex/cli) in **both directions**, plus Google's Gemini 4 Neon and Carbon (through the Antigravity CLI) and xAI's Grok (through the Grok Build CLI) from Claude Code, with a script owning every flag so the model classifies but never improvises.

This is the setup I run daily as Chief Agent Officer at the Marketing + Media Alliance, extracted and stripped of anything organization-specific. Every claim below was verified against a named CLI version on a stated date, and the failure modes in the "what this cost to get right" sections are ones that actually bit.

- **Claude Code → Codex:** An Opus 5.5 orchestrator keeps planning and synthesis; research, review, retrieval, and bulk edits go to Sonnet 5.5/Haiku 5.5 subagents or to Codex workers on GPT-6.2 Sol (everyday work), GPT-6.3 Astra (review and the hardest calls), or GPT-6 Luna (mechanical work). Codex models are resolved from the live catalog at call time, not pinned.
- **Codex → Claude Code:** A Codex session sends the same shapes of work the other way, to Haiku 5.5, Sonnet 5.5, and Opus 5.5 workers.
- **Claude Code → Gemini:** writing-heavy work (drafts, rewrites, a third-family read on prose), folder investigations and images go to Gemini 4 Neon and Gemini Helium through the Antigravity CLI on a Google AI Pro or Ultra subscription, and the hardest reasoning can go to Gemini 4 Carbon. See [Gemini through the Antigravity CLI](#gemini-through-the-antigravity-cli).
- **Claude Code → Grok:** a fourth-family opinion or approval vote, and live web and X research, go to Grok through the Grok Build CLI on a SuperGrok subscription. Every run is read-only. See [Grok through the Grok Build CLI](#grok-through-the-grok-build-cli).
- **Claude Code → your other Claude login:** a second login (say, work and personal) runs side by side with the same configuration. A conversation can move between the two, and a task can run on the other login. See [Two Claude logins](#two-claude-logins-one-configuration).

Two reasons to run it either way:

1. **It cuts expensive-model token burn.** Ad-hoc subagents inherit the session model, so an Opus session burns Opus on grep work unless something pins it. The Codex and Claude wrappers pin it per class.
2. **It spreads load across subscriptions.** Claude, ChatGPT, Google AI and SuperGrok quota are separate pools, so leaf work crossing the boundary makes each last longer. You also get the cross-family bonus: a GPT, Gemini or Grok model reviewing Claude's work, or a Claude model reviewing GPT's, catches errors two same-family models agree on.

You don't invoke any of this by hand. You talk to whichever CLI you're in; the skill and rules make it classify and route on its own:

- "Fix the flaky retry test" → the fix happens locally, then verification goes cross-family as a `review`-class call.
- "What does our webhook layer actually do?" → an `explore` or `ingest` worker, with only the summary returning to your context.
- "Get a second opinion on this migration plan" → a `review`-class call, framed as feedback, not a bug hunt.
- A 40-file mechanical refactor → fan out to the cheapest tier, synthesize on the orchestrator.

![One orchestrator, two pools of cheaper workers](assets/architecture.svg)

## Models and list prices

<!-- catalog:start -->

Generated from models/catalog.json on 2026-12-25.

| Provider | Model | Status | Role in this kit | API USD/1M tokens in / out | Released |
| --- | --- | --- | --- | --- | --- |
| anthropic | Claude Opus 5.6 (`claude-opus-5-6`) | adopted | claude-run.sh hardest, claude-run.sh review --escalate | [$4 / $20](https://platform.claude.com/docs/en/about-claude/pricing) (2026-12-21) · Standard uncached text rates. | n/a |
| anthropic | Claude Opus 5.5 (`claude-opus-5-5`) | retired | n/a | [$4 / $20](https://platform.claude.com/docs/en/about-claude/pricing) (2026-12-20) · Standard uncached text rates. | 2026-09-22 |
| anthropic | Claude Sonnet 5.6 (`claude-sonnet-5-6`) | adopted | claude-run.sh implement, claude-run.sh explore, claude-run.sh review, claude-run.sh commit --escalate, claude-run.sh ingest --escalate | [$2 / $10](https://platform.claude.com/docs/en/about-claude/pricing) (2026-12-21) · Standard uncached text rates. | n/a |
| anthropic | Claude Sonnet 5.5 (`claude-sonnet-5-5`) | retired | n/a | [$2 / $10](https://platform.claude.com/docs/en/about-claude/pricing) (2026-12-20) · Standard uncached text rates. | 2026-09-28 |
| anthropic | Claude Haiku 5.5 (`claude-haiku-5-5`) | adopted | claude-run.sh commit, claude-run.sh ingest | [$0.10 / $0.50](https://platform.claude.com/docs/en/about-claude/pricing) (2026-12-20) · Up to 100,000 input tokens. Above that threshold, rates are $0.50 / $2.50. | 2026-10-07 |
| google | Gemini 4 Neon (`gemini-4-neon`) | adopted | agy-run.sh prose, agy-run.sh review, agy-run.sh image, agy-run.sh task planner | [$3 / $15](https://aistudio.google.com/docs/pricing) (2026-12-20) · Standard uncached text rates. | 2026-11-18 |
| google | Gemini 4 Carbon (`gemini-4-carbon`) | adopted | agy-run.sh hardest, agy-run.sh review --escalate, agy-run.sh image --escalate, agy-run.sh task planner --escalate | [$4 / $20](https://aistudio.google.com/docs/pricing) (2026-12-20) · Standard uncached text rates. | 2026-11-10 |
| google | Gemini 4 Hydrogen (`gemini-4-hydrogen`) | adopted | agy-run.sh task executor | [$1.50 / $7.50](https://aistudio.google.com/docs/pricing#gemini-4-hydrogen) (2026-12-20) · Standard uncached text rates. | 2026-11-12 |
| google | Gemini Helium (`gemini-helium`) | adopted | agy-run.sh fast | [$1.50 / $7.50](https://aistudio.google.com/docs/pricing#gemini-helium) (2026-12-20) · Standard uncached text rates. | 2026-12-18 |
| google | Gemini Pro Orchestrator (Neon) (`gemini-pro-orchestrator-neon`) | adopted | agy-run.sh task | n/a | n/a |
| google | Gemini Pro Orchestrator (Carbon) (`gemini-pro-orchestrator`) | adopted | agy-run.sh task --escalate | n/a | n/a |
| openai | GPT-6.3 Astra (`gpt-6.3-astra`) | adopted | codex-run.sh review, codex-run.sh hardest, codex-run.sh implement --escalate, codex-run.sh explore --escalate, codex-run.sh ingest --escalate, codex-run.sh prose --escalate, Codex agent sol-reviewer | [$8 / $40](https://developers.openai.com/api/docs/pricing) (2026-12-20) · Standard rates for prompts up to 272,000 input tokens. | 2026-12-11 |
| openai | GPT-6.2 Sol (`gpt-6.2-sol`) | adopted | codex-run.sh implement, codex-run.sh explore, codex-run.sh ingest, codex-run.sh prose, Codex agent terra-ingest | [$2 / $10](https://developers.openai.com/api/docs/pricing) (2026-12-20) · Standard rates for prompts up to 272,000 input tokens. | 2026-11-17 |
| openai | GPT-6 Luna (`gpt-6-luna`) | adopted | codex-run.sh commit, Codex agent luna-leaf | [$0.10 / $0.50](https://developers.openai.com/api/docs/pricing) (2026-12-20) · Standard rates for prompts up to 272,000 input tokens. | 2026-09-22 |
| xai | Grok 4.7 (`grok-4.7`) | adopted | grok-run.sh review, grok-run.sh prose, grok-run.sh research, grok-run.sh task, grok-run.sh fast | [$2 / $6](https://docs.grok.com/developers/pricing) (2026-12-20) · Below 200,000 input tokens. Long-context rates are $4 / $12. | 2026-09-21 |
| anthropic | Claude Fable 5.1 (`claude-fable-5-1`) | retired | n/a | [$10 / $50](https://platform.claude.com/docs/en/about-claude/pricing) (2026-12-20) · Standard uncached text rates. | 2026-09-01 |
| anthropic | Claude Fable 5.2 (`claude-fable-5-2`) | candidate | n/a | [$8 / $40](https://platform.claude.com/docs/en/about-claude/pricing) (2026-12-20) · Standard uncached text rates. | 2026-11-09 |
| anthropic | Claude Fable 5 (`claude-fable-5`) | retired | n/a | n/a | n/a |
| anthropic | Claude Opus 4.5 (`claude-opus-4-5-20251101`) | retired | n/a | n/a | n/a |
| anthropic | Claude Opus 4.6 (`claude-opus-4-6`) | retired | n/a | n/a | n/a |
| anthropic | Claude Opus 4.7 (`claude-opus-4-7`) | retired | n/a | n/a | n/a |
| anthropic | Claude Opus 4.8 (`claude-opus-4-8`) | retired | n/a | n/a | n/a |
| anthropic | Claude Sonnet 4.6 (`claude-sonnet-4-6`) | retired | n/a | n/a | n/a |
| openai | `gpt-6.1-terra` | candidate | n/a | n/a | n/a |
| anthropic | Claude Opus 5 (`claude-opus-5`) | retired | n/a | [$5 / $25](https://platform.claude.com/docs/en/about-claude/pricing) (2026-12-20) · Standard uncached text rates. | n/a |
| anthropic | Claude Sonnet 5 (`claude-sonnet-5`) | retired | n/a | [$2 / $10](https://platform.claude.com/docs/en/about-claude/pricing) (2026-12-20) · Standard uncached text rates. | n/a |
| anthropic | Claude Haiku 4.5 (`claude-haiku-4-5-20251001`) | retired | n/a | [$1 / $5](https://platform.claude.com/docs/en/about-claude/pricing) (2026-12-20) · Standard uncached text rates. | n/a |
| google | Gemini 4 Argon (`gemini-4-argon`) | retired | n/a | n/a | n/a |
| google | Gemini 3.8 Flash (`gemini-3.8-flash`) | retired | n/a | n/a | n/a |
| google | Gemini Pro Orchestrator (Argon) (`gemini-pro-orchestrator-argon`) | retired | n/a | n/a | n/a |
| openai | GPT-6.2 Astra (`gpt-6.2-astra`) | retired | n/a | [$8 / $40](https://developers.openai.com/api/docs/models/gpt-6.2-astra) (2026-12-20) · Standard rates for prompts up to 272,000 input tokens. | 2026-11-17 |
| openai | GPT-6 Astra (`gpt-6-astra`) | retired | n/a | [$10 / $50](https://developers.openai.com/api/docs/models/gpt-6-astra) (2026-12-20) · Standard rates for prompts up to 272,000 input tokens. | 2026-09-03 |
| openai | GPT-6.1 Sol (`gpt-6.1-sol`) | retired | n/a | [$2 / $10](https://developers.openai.com/api/docs/models/gpt-6.1-sol) (2026-12-20) · Standard rates for prompts up to 272,000 input tokens. | 2026-09-29 |
| openai | GPT-6 Sol (`gpt-6-sol`) | retired | n/a | [$2 / $10](https://developers.openai.com/api/docs/models/gpt-6-sol) (2026-12-20) · Standard rates for prompts up to 272,000 input tokens. | 2026-09-22 |
| openai | GPT-5.6 Luna (`gpt-5.6-luna`) | retired | n/a | [$0.20 / $1.20](https://developers.openai.com/api/docs/models/gpt-5.6-luna) (2026-12-20) · Standard rates for prompts up to 272,000 input tokens. | n/a |
| xai | Grok 4.6 (`grok-4.6`) | retired | n/a | [$2 / $6](https://docs.grok.com/developers/pricing) (2026-12-20) · Below 200,000 input tokens. Long-context rates are $4 / $12. | n/a |
| xai | `grok-4.5` | candidate | n/a | n/a | n/a |
| xai | `grok-4.7-build-fast` | candidate | n/a | n/a | n/a |

<!-- catalog:end -->

## Cost per task (independent benchmarks)

List price per token says little about what a task costs, because models differ in how many tokens they spend; Lukas Schwab's [Don't Pay Claude API Rates](https://lukasschwab.me/blog/gen/dont-pay-claude-api-rates.html) (2026-12-15) makes the case with linear cost-per-task charts. The tables below come from the same catalog as the price table, one table per benchmark and version, because each source counts cost differently (per task on a fixed panel, per test, per solved task). Compare rows within a table, never across tables.

<!-- catalog:scores:start -->

Generated from models/catalog.json on 2026-12-25.

### Artificial Analysis Intelligence Index v5.1

| Model | Effort | Score | Cost | Harness | Source date |
| --- | --- | --- | --- | --- | --- |
| Claude Opus 5.5 (`claude-opus-5-5`) | low | 32 index points | 1.16 USD per task | n/a | [2026-12-20](https://artificialanalysis.ai/models/comparisons/claude-opus-5-5-vs-gpt-6-2-sol) |
| Claude Opus 5.5 (`claude-opus-5-5`) | medium | 45 index points | 2.91 USD per task | n/a | [2026-12-20](https://artificialanalysis.ai/models/comparisons/claude-opus-5-5-vs-gpt-6-2-sol) |
| Claude Sonnet 5.5 (`claude-sonnet-5-5`) | low | 23 index points | 0.63 USD per task | n/a | [2026-12-20](https://artificialanalysis.ai/models/comparisons/claude-sonnet-5-5-vs-gpt-6-3-astra) |
| Claude Sonnet 5.5 (`claude-sonnet-5-5`) | medium | 28 index points | 0.94 USD per task | n/a | [2026-12-20](https://artificialanalysis.ai/models/comparisons/claude-sonnet-5-5-vs-gpt-6-3-astra) |
| Claude Sonnet 5.5 (`claude-sonnet-5-5`) | high | 38 index points | 1.98 USD per task | n/a | [2026-12-20](https://artificialanalysis.ai/models/comparisons/claude-sonnet-5-5-vs-gpt-6-3-astra) |
| Claude Haiku 5.5 (`claude-haiku-5-5`) | low | 17 index points | 0.18 USD per task | n/a | [2026-12-20](https://artificialanalysis.ai/models/comparisons/glm-5-4-vs-claude-haiku-5-5) |
| GPT-6.2 Sol (`gpt-6.2-sol`) | low | 36 index points | 0.22 USD per task | n/a | [2026-12-20](https://artificialanalysis.ai/models/comparisons/claude-opus-5-5-vs-gpt-6-2-sol) |
| GPT-6.2 Sol (`gpt-6.2-sol`) | medium | 48 index points | 0.47 USD per task | n/a | [2026-12-20](https://artificialanalysis.ai/models/comparisons/claude-opus-5-5-vs-gpt-6-2-sol) |
| GPT-6.2 Sol (`gpt-6.2-sol`) | high | 51 index points | 0.65 USD per task | n/a | [2026-12-20](https://artificialanalysis.ai/models/comparisons/claude-opus-5-5-vs-gpt-6-2-sol) |
| GPT-6.2 Sol (`gpt-6.2-sol`) | max | 54 index points | 1.14 USD per task | n/a | [2026-12-20](https://artificialanalysis.ai/models/comparisons/claude-opus-5-5-vs-gpt-6-2-sol) |

### Vals Terminal-Bench 4.1

| Model | Effort | Score | Cost | Harness | Source date |
| --- | --- | --- | --- | --- | --- |
| Claude Opus 5.5 (`claude-opus-5-5`) | n/a | 62.12% | 13.48 USD per test | mini-swe-agent (avg@3) | [2026-12-20](https://www.vals.ai/benchmarks/terminal-bench-4-1) |
| Claude Sonnet 5.5 (`claude-sonnet-5-5`) | n/a | 63.64% | 10.75 USD per test | mini-swe-agent (avg@3) | [2026-12-20](https://www.vals.ai/benchmarks/terminal-bench-4-1) |
| Claude Haiku 5.5 (`claude-haiku-5-5`) | n/a | 35.86% | 3.12 USD per test | mini-swe-agent (avg@3) | [2026-12-20](https://www.vals.ai/benchmarks/terminal-bench-4-1) |
| Gemini 4 Neon (`gemini-4-neon`) | n/a | 63.64% | 6.42 USD per test | mini-swe-agent (avg@3) | [2026-12-20](https://www.vals.ai/benchmarks/terminal-bench-4-1) |
| Gemini 4 Carbon (`gemini-4-carbon`) | n/a | 64.14% | 7.45 USD per test | mini-swe-agent (avg@3) | [2026-12-20](https://www.vals.ai/benchmarks/terminal-bench-4-1) |
| Gemini 4 Hydrogen (`gemini-4-hydrogen`) | n/a | 53.53% | 7.56 USD per test | mini-swe-agent (avg@3) | [2026-12-20](https://www.vals.ai/benchmarks/terminal-bench-4-1) |
| Gemini Helium (`gemini-helium`) | n/a | 46.97% | 1.27 USD per test | mini-swe-agent (avg@3) | [2026-12-20](https://www.vals.ai/benchmarks/terminal-bench-4-1) |
| GPT-6.3 Astra (`gpt-6.3-astra`) | n/a | 71.72% | 5.53 USD per test | mini-swe-agent (avg@3) | [2026-12-20](https://www.vals.ai/benchmarks/terminal-bench-4-1) |
| GPT-6.2 Sol (`gpt-6.2-sol`) | n/a | 58.08% | 1.13 USD per test | mini-swe-agent (avg@3) | [2026-12-20](https://www.vals.ai/benchmarks/terminal-bench-4-1) |
| Claude Fable 5.2 (`claude-fable-5-2`) | n/a | 66.16% | 14.56 USD per test | mini-swe-agent (avg@3) | [2026-12-20](https://www.vals.ai/benchmarks/terminal-bench-4-1) |
| GPT-6.2 Astra (`gpt-6.2-astra`) | n/a | 65.66% | 4.69 USD per test | mini-swe-agent (avg@3) | [2026-12-20](https://www.vals.ai/benchmarks/terminal-bench-4-1) |
| GPT-6.1 Sol (`gpt-6.1-sol`) | n/a | 55.56% | 1.72 USD per test | mini-swe-agent (avg@3) | [2026-12-20](https://www.vals.ai/benchmarks/terminal-bench-4-1) |

<!-- catalog:scores:end -->

What this means for routing (read 2026-12-20):

- **Sol carries the everyday Codex classes:** on Terminal-Bench 4.1 GPT-6.2 Sol scores 58.08% for $1.13 a test, four points under Opus 5.5 at a twelfth of its cost per test, and on the Intelligence Index Sol at medium effort (48) outscores Opus 5.5 at medium (45) for about a sixth of the cost per task.
- **Astra is worth its price only where a wrong verdict is expensive:** GPT-6.3 Astra leads Terminal-Bench 4.1 at 71.72% for $5.53 a test, under half of Opus 5.5's $13.48, so the `review` and `hardest` classes go there by default and the everyday classes reach it only through `--escalate`.
- **A cheaper token can cost more per task:** Haiku 5.5 costs a twentieth of Sol per token (on prompts up to 100,000 tokens), yet it spent $3.12 per Terminal-Bench test to Sol's $1.13 and solved far fewer. Pick model and effort together by cost per completed task.
- **General benchmarks don't settle a specific job:** a small eval on the job's real inputs can reverse an index ranking, so run one before moving a task to a cheaper model.

## When delegation pays (the evidence)

This kit implements the orchestrator-worker pattern: a strong model plans and delegates, cheaper workers loop to completion, only summaries come back. Anthropic's September 2026 [cost and intelligence guide](https://platform.claude.com/docs/en/about-claude/models/optimizing-for-cost-and-intelligence) is the most careful public measurement of when that pays, and it is narrower than the launch-week coverage suggested:

- **It pays on work too big for one context:** On a 21.6M-token corpus sweep (14 Python packages, 130 planted defects), a Fable 5.1 lead over 25 Sonnet 5 workers cost 47% to 55% less than Fable 5.1 alone ($468 to $552 per episode solo), finished in about 2.3 hours instead of 15 to 20, and scored 10 to 12 points below Fable's best while beating Sonnet 5 alone outright.
- **It pays as insurance against the cost tail on routine work:** On a slice of easy BrowseComp problems, Fable 5 coordinating one Sonnet 5 worker cost about half of Fable 5 alone on average and about a third at the 90th percentile ($12 vs $33).
- **It does not pay on hard, single-thread work:** On the full BrowseComp set, Fable 5 alone reached the coordinator's accuracy at 22% to 30% lower cost. Anthropic's summary: when work is one dependent chain or fits in one context, the plan, handoff, and merge cost more than the orchestrator's own model at lower effort.
- **The advisor pattern (cheap executor, strong model on call) is a quality lever, not a savings lever:** Opus 5.5 at high effort with a Fable 5.1 advisor scored 1.7 points above Opus 5.5 alone at high effort, a gap Anthropic calls "at the edge of run-to-run noise", for about 2.1x the money.

Launch coverage in July ([the-decoder](https://the-decoder.com/anthropics-fix-for-fable-5s-high-cost-is-turning-it-into-a-manager-that-delegates-to-sonnet-5/)) reported the orchestrator reaching 96% of Fable 5's BrowseComp score at 46% of the cost. The current guide reports a different full-set comparison, with Fable 5 alone matching coordinator accuracy at 22% to 30% lower cost; whether the two setups are comparable is not documented. Earlier versions of this README quoted exact per-problem figures from that period that we can no longer source, so they have been removed.

That is why this kit routes by class instead of delegating everything: bulky, parallel, read-heavy work (`explore`, `ingest`, multi-file `implement`) goes out; a single hard reasoning chain stays with the orchestrator or goes to one `hardest` call. It also extends Anthropic's setup in two ways: the worker pool spans **two model families** (Claude and GPT-6), and routing is **deterministic** (pinned definitions and a flag-owning script) rather than left to the orchestrator's judgment on each spawn.

Everything here was built by fixing real failure modes, each independently verified (July 2026, codex-cli 0.144.1, Claude Code 2.1.x):

- `-c 'mcp_servers={}'` is a **no-op** (TOML table overrides merge), so the popular "disable MCP for speed" advice never worked; the real switch is `--ignore-user-config`.
- Codex's config default model is whatever the desktop app last wrote, so anything relying on it drifts silently.
- Sessions whose parent model uses multi-agent v2 (Astra, Sol, Terra) get spawn tools that **hide** `model`/`reasoning_effort` ([openai/codex#31814](https://github.com/openai/codex/issues/31814)), silently running every subagent on the parent model; two feature flags restore them.
- `codex exec` hangs on piped stdin in background runs; piping its stdout through `tail` silently truncates findings.
- Claude Code subagents default to `model: inherit`, so ad-hoc spawns from an Opus session burn Opus on mechanical work.

## What to install

Install the half that matches the CLI you drive. Most people want one; installing both makes delegation work whichever session they happen to be in.

**In Claude Code** (delegates out to Codex):

```bash
cp -r for-claude-code/skills/cross-model-delegation ~/.claude/skills/
mkdir -p ~/.claude/agents && cp for-claude-code/agents/*.md ~/.claude/agents/   # optional, model-pinned templates
cp -r for-claude-code/skills/claude-accounts ~/.claude/skills/                     # optional, second Claude login
cp -r for-claude-code/skills/session-control ~/.claude/skills/                     # optional, needs cmux: compact, switch logins, toggle MCP
```

Upgrading from 2.x: the Claude Code skill and plugin were renamed from `delegate-to-codex` to `cross-model-delegation` in 3.0.0 when Gemini joined. Remove `~/.claude/skills/delegate-to-codex` (or uninstall the old plugin), install the new one, and update the guard hook path below.

**In Codex** (delegates out to Claude Code):

```bash
cp -r for-codex/skills/delegate-to-claude ~/.codex/skills/
mkdir -p ~/.codex/agents && cp for-codex/agents/*.toml ~/.codex/agents/          # optional, Codex fan-out roles
```

**As a plugin marketplace**, which is the version that keeps updating:

```bash
# Claude Code
/plugin marketplace add alectivism/cross-model-agent-delegation

# Codex
codex plugin marketplace add alectivism/cross-model-agent-delegation
```

Requires: both CLIs installed and logged in (`codex login`, `claude auth`), plus `jq` for the guard hooks, Codex tier resolution and follow-up sessions, and `python3`. The Gemini wrapper also needs the Antigravity CLI (`agy`) signed in to a Google account with an AI Pro or Ultra plan, and the Grok wrapper needs the Grok Build CLI (`grok`) signed in to a SuperGrok plan. Also add the routing rules from [`docs/claude-md-snippet.md`](docs/claude-md-snippet.md) to your `CLAUDE.md`. That's the always-in-context layer that makes delegation happen by default instead of on request.

Each skill loads automatically when a task smells like cross-model delegation ("ask GPT", "get Claude's read", "second opinion", "offload this review"), or when the orchestrator decides on its own that a subtask is worker work. It classifies into one of seven classes (`commit`, `implement`, `explore`, `ingest`, `review`, `hardest`, `prose`) and runs the wrapper, which owns every flag. You never type the invocation yourself, though you can:

```bash
~/.claude/skills/cross-model-delegation/scripts/codex-run.sh review "Here is a plan and its context: ..."
~/.claude/skills/cross-model-delegation/scripts/agy-run.sh   review "Here is a draft and its audience: ..."
~/.claude/skills/cross-model-delegation/scripts/grok-run.sh  review "Here is a plan and its context: ..."
~/.codex/skills/delegate-to-claude/scripts/claude-run.sh  review "Here is a plan and its context: ..."
```

### Optional: hard enforcement hooks

An instruction is a nudge; a hook is a gate. Each side ships a guard that blocks raw CLI calls, with an explicit bypass (`CODEX_RAW=1` / `CLAUDE_RAW=1`). In `~/.claude/settings.json`:

```json
{
  "hooks": {
    "PreToolUse": [{
      "matcher": "Bash",
      "hooks": [{
        "type": "command",
        "command": "~/.claude/skills/cross-model-delegation/scripts/codex-guard.sh",
        "timeout": 10
      }]
    }]
  }
}
```

If you installed through `/plugin install` instead of copying, the script sits in the plugin's install folder (`~/.claude/plugins/cache/cross-model-agent-delegation/cross-model-delegation/<version>/skills/cross-model-delegation/scripts/codex-guard.sh`); point the hook there and update the version after upgrades. `for-codex/skills/delegate-to-claude/scripts/claude-guard.sh` is the mirror, reading the same JSON envelope on stdin.

## Safety guards (separate plugin)

`agent-guards` is a third plugin in the same marketplace, versioned on its own (`guards-v*` tags). It adds pre-tool checks that stop an agent from printing secrets, deleting protected folders, killing every process that matches a name, pushing the wrong branch, and reading huge files whole. It runs in Claude Code and Codex as a plugin and in Antigravity through an installer. Install it with `/plugin install agent-guards@cross-model-agent-delegation` (Claude Code) or `codex plugin add agent-guards@cross-model-agent-delegation` (Codex, then trust it in `/hooks`). Details, settings and the per-tool support table: [guards/README.md](guards/README.md).

## How the routing works

Same core classes on both sides, so the mental model transfers. Each maps to a model tier, an effort level, and a write posture.

On the Codex side, models are **resolved, not pinned**. `codex-models.sh` reads Codex's own server-fetched catalog (`~/.codex/models_cache.json`, refreshed on every `codex` run) and resolves three tiers by model family, newest generation first: `frontier` (newest Astra), `standard` (newest Sol), and `fast` (newest Luna), each following any server `upgrade` pointer and falling back up a tier if its family disappears. It does not use catalog rank, which is picker order: on 2026-09-22 the catalog listed GPT-6 Sol above GPT-6 Astra. Versions are compared zero-padded, so `gpt-6.1-sol` outranks `gpt-6-sol`; the original unpadded sort ranked `6` above `6.1`, so the first catalog to list both kept routing to the older Sol until the fix on 2026-09-30. A new GPT release is picked up on the next call with no edit to the kit, once the CLI is new enough to list it (GPT-6.1 Sol needs codex-cli 0.159.x). `codex-models.sh check` shows the catalog, the resolved tiers, and whether the installed agent TOMLs in `$CODEX_HOME/agents` (normally `~/.codex/agents`, copied from `for-codex/agents`, tagged `# codex-tier:`) have drifted; `sync-agents` rewrites them.

**Claude Code to Codex** (`codex-run.sh`):

| Class | Tier / effort | Sandbox | For |
|---|---|---|---|
| `commit` | fast / low | read-only | commit messages, renames, trivial mechanical |
| `implement` | standard / medium | workspace-write | bounded, specified code changes |
| `explore` | standard / medium | read-only | ambiguous work needing repo exploration or judgment |
| `ingest` | standard / medium | read-only | long-context read-heavy extraction |
| `review` | frontier / medium | read-only | adversarial review, verdicts, architecture |
| `hardest` | frontier / high | read-only | after another class failed, or genuinely hardest; `--escalate` = xhigh, `--effort ultra` adds Codex-side automatic sub-agent delegation |
| `prose` | standard / medium | read-only | readability and copy editing of reader-facing text by a second model |

`--escalate` lifts any standard class to frontier.

**Codex to Claude Code** (`claude-run.sh`):

| Class | Model / effort | Tools | For |
|---|---|---|---|
| `commit` | haiku / low | read-only | commit messages, renames, trivial mechanical |
| `implement` | sonnet / high | write (`acceptEdits`) | small, fully specified code changes |
| `explore` | sonnet / medium | read-only | ambiguous work needing repo exploration or judgment |
| `ingest` | haiku / medium | read-only | long-context read-heavy extraction |
| `review` | sonnet / high | read-only | adversarial review, verdicts, architecture |
| `hardest` | opus / xhigh | read-only | after a cheaper class failed |

`--escalate` moves one rung up on either side (allowed after a failure, or upfront when a wrong verdict triggers something irreversible). `--effort <level>` tunes effort within a class on either side (`low`..`max`; `codex-run.sh` also accepts `ultra` on models that support it) while the model stays class-assigned. The rest are `codex-run.sh` only: `--model <slug>` pins a slug for one call when you need an A/B, and `--priority` (formerly `--fast-tier`) opts into Codex's Fast service tier, which bills 2x included subscription usage on GPT-6.2 Astra and Sol and 2.5x on older models, and 2x on purchased credits for all of them ([Codex pricing](https://learn.chatgpt.com/docs/pricing#speed-multipliers), checked 2026-12-06); OpenAI's speed page puts it at about 1.5x on GPT-6.2 Astra ([Codex speed](https://learn.chatgpt.com/docs/agent-configuration/speed)), while Codex's own model catalog says 2x for GPT-6.2; the wrapper pins `service_tier="default"` otherwise, because the catalog's per-model default is Fast and `--ignore-user-config` would let it through. The design principle: **the LLM only classifies; code owns the flags.** Determinism comes from shrinking the judgment surface to one enum, not from asking the model to remember rules.

`codex-run.sh` also bakes in `--ignore-user-config` (drops ~20 MCP servers and ~50 plugins that otherwise cold-start for minutes), an explicit sandbox, unsetting every exported `*_KEY` and `*_TOKEN` variable (so a key in your shell can't override your ChatGPT login; a Codex login made with `codex login --with-api-key` still bills that key), output to a file instead of stdout, `</dev/null` (background hang fix), and the [#31814](https://github.com/openai/codex/issues/31814) feature flags so a v2-parent orchestrator can actually route cheaper leaves.

`--ignore-user-config` alone does not make Codex headless: on codex-cli 0.177.4 (2026-12-13) ChatGPT connectors (over 1,800 tools), bundled plugin servers, computer use and web search still loaded. The wrapper turns off every feature whose name contains plugin, computer or browser, plus apps, then reads `codex features list` with the same overrides and exits 3 before sending the prompt unless each one reads false. Web search is turned off by config (`web_search="disabled"`), which that command doesn't report; `--web` sets it to live. `--apps gmail,slack` turns on only the read-only tools of the connectors you name, and `--list-apps` lists the connectors in Codex's local cache from the last session that had apps on.

`claude-run.sh` bakes in `--strict-mcp-config` and `--disable-slash-commands`, full model IDs rather than aliases, a read-only tool allowlist with no shell, the prompt on stdin, `env -u ANTHROPIC_API_KEY`, and a worker-framing system prompt so the reply comes back as an answer rather than an offer of next steps.

### Gemini through the Antigravity CLI

Google retired the consumer Gemini CLI in June 2026; the Antigravity CLI (`agy`) replaced it and runs on a Google AI Pro or Ultra subscription through a Google account login, with no API key. Neon is the default model. Carbon, Google's strongest and the heaviest on quota, runs only on `hardest` or `--escalate`, following Google's [model guide](https://antigravity.google/docs/models/): Orchestrator for most multi-step work, Neon or Carbon alone when every step needs deep reasoning, Hydrogen for fast, well-defined work.

| Class | Model | `--escalate` | For |
|---|---|---|---|
| `prose` | Gemini 4 Neon (Medium) | Neon (High) | drafting, rewriting, tone and voice critique |
| `review` | Gemini 4 Neon (High) | Carbon (High) | third-family second opinion on a draft, plan, argument or code |
| `hardest` | Gemini 4 Carbon (High) | (top rung) | a consequential verdict, long multi-constraint analysis, security or science |
| `task` | Orchestrator (Neon): Neon plans, Gemini 4 Hydrogen executes | Orchestrator (Carbon) | multi-step investigation of a `-C` folder (agy can write there: pass a copy) |
| `fast` | Gemini Helium (Low) | Helium (Medium) | extraction, mechanical edits, large-file reads |
| `image` | Gemini 4 Neon (Medium) | Carbon (High) | images: agy's image tool renders with a fixed model (Nano Banana 2 per Google's docs), and the class model writes the brief |

`agy-run.sh` starts agy in an empty temp dir (headless agy can write inside its working folder, so pass `-C` only for a folder it may change, or a copy), unsets every `*_KEY` and `*_TOKEN` variable so the call bills the subscription, passes the prompt as `--print="..."` (agy's `-p` otherwise swallows the next flag as the prompt), and writes the answer to the `OUT=` file. `--session` and `--resume <id>` continue a conversation. `agy -p /usage --output-format json` prints the 5-hour and weekly quota with no model call. agy also serves Claude Opus/Sonnet 5.5 from a separate, small Claude/GPT pool on the same subscription: a fallback for self-contained prompts when your Claude quota is tight. Details: [`references/gemini-agy.md`](for-claude-code/skills/cross-model-delegation/references/gemini-agy.md).

### Grok through the Grok Build CLI

xAI's Grok Build CLI (`grok`) runs on a SuperGrok subscription through a grok.com login. `grok-run.sh` uses the newest plain `grok-X.Y` from `grok models` (grok-4.7 on 2026-12-04, resolved by `grok-models.py` and cached 24 hours), so a release needs no edit:

| Class | Effort | For |
|---|---|---|
| `review` | medium | fourth-family opinion or approval vote on a draft, plan, argument or code |
| `prose` | medium | critique of reader-facing prose |
| `research` | medium, web and X search on | what changed this week, launches, what practitioners are saying |
| `task` | medium | read-only investigation of a `-C` folder |
| `fast` | low | extraction, classification |

Every run is read-only by construction: built-in tools cut to `read_file`, `grep` and `list_dir` (plus `web_fetch` in `research`), MCP meta-tools removed, `--sandbox read-only`, and an untrusted temp working folder with grok's Claude Code and Cursor imports turned off, so `-C` can point at the real folder. Read-only limits writes, not reads: grok can read any file your account can, and `-C` only tells it where to look. Key variables are unset so a lapsed login fails instead of billing `XAI_API_KEY`. A high-effort review of a folder took 16 minutes and about 1% of the weekly allowance on 2026-12-04, so `review` defaults to medium. Details: [`references/grok.md`](for-claude-code/skills/cross-model-delegation/references/grok.md).

### What the Claude side cost to get right (verified 2026-07-27, Claude Code 2.1.220)

Every one of these was found by running it, not by reading the docs:

- **`--model haiku` silently ran Sonnet 5:** On 2.1.220 `haiku` wasn't a documented alias and fell through to Sonnet, so a haiku-tier call billed at Sonnet with nothing in the output saying so. Proof is in `--output-format json` → `modelUsage`. By 2.1.286 (re-checked 2026-09-30) all four aliases resolve correctly, but the wrapper still pins full IDs (now `claude-haiku-5-5`, `claude-sonnet-5-5`, `claude-opus-5-5`) so an alias change can never move a tier silently.
- **`--strict-mcp-config` took a fully loaded machine from 123 tools to 29 built-ins:** Those 94 tool schemas load every turn otherwise.
- **`--bare` is a trap:** It looks like the equivalent of Codex's `--ignore-user-config`, but it also forces auth to `ANTHROPIC_API_KEY` or an `apiKeyHelper` and never reads OAuth or the keychain. On a subscription it either fails or quietly bills the API.
- **The prompt must go on stdin:** `--tools`, `--add-dir`, `--allowedTools`, and `--mcp-config` are variadic, so a trailing positional prompt is swallowed as another value. The symptom is `Input must be provided either through stdin or as a prompt argument` when you clearly passed one.
- **Plan mode is the wrong lock for a worker:** `--permission-mode plan` does block writes including through Bash, but it drags the interactive framing along: workers write plan documents into `~/.claude/plans/` and end on "shall I proceed?". Dropping Bash from the allowlist is the stronger lock and the quieter one. Confirmed by asking a `review` worker to overwrite a file: it declines in one line and the file is untouched.
- **There is no `-C`:** The CLI has no working-directory flag; the wrapper `cd`s and passes `--add-dir`.

## Claude-side subagents: how model/effort pinning actually works

Facts current as of Claude Code 2.1.x ([docs](https://code.claude.com/docs/en/sub-agents)):

- Agent frontmatter supports **`model:`** (`sonnet`, `opus`, `haiku`, full ID, or `inherit`) and **`effort:`** (`low`..`max`). Both default to inheriting the session.
- **Model is settable at call time; effort is not:** The Agent tool exposes a per-call `model` override, but no effort parameter; effort only exists in definitions. So an instruction like "scale reasoning effort to difficulty" is unactionable for ad-hoc spawns; the orchestrator has no knob to turn. If you want effort routing, ship named agents with effort presets and instruct by agent name. That asymmetry is why this kit is definitions-first.
- **A global default exists, but it ranks last:** `CLAUDE_CODE_SUBAGENT_MODEL` sets the model for subagents, teammates, and workflow agents that are not assigned one another way; a per-call `model` and a definition's `model` (including `inherit`) both beat it. `CLAUDE_CODE_SUBAGENT_MODEL_FORCE=1` (v2.1.257+) makes it win over everything, built-ins included ([docs](https://code.claude.com/docs/en/sub-agents)). Pinning per definition is still the precise tool; the env var is the safety net.
- **Built-ins differ:** Explore and Plan inherit the session model capped at Opus; `general-purpose` and one-off subagents follow per-call `model`, then frontmatter, then `CLAUDE_CODE_SUBAGENT_MODEL`, then the session model; `claude-code-guide` runs on Haiku. An Opus session that spawns an ad-hoc researcher with no `model` and no env default runs it on Opus. This is the single biggest silent cost leak; the templates in `for-claude-code/agents/` exist to close it.
- **Bake the return format into each definition:** A subagent's report is appended to the main conversation and re-read on every subsequent turn, so a worker that dumps raw output taxes the orchestrator forever after. Every template in `for-claude-code/agents/` specifies what its final message must contain.
- Distribution: user-level (`~/.claude/agents/`), project (`.claude/agents/`), Enterprise **managed subagents** (managed settings directory; override same-named user/project agents), or a **plugin `agents/` directory**, the packaging unit that also reaches Cowork. Org admins can force-install plugins (Organization settings → Plugins, or `managed-settings.json`); note CLI users still install with `/plugin install`, and plugin agents ignore `hooks`, `mcpServers`, and `permissionMode` frontmatter. Skills cannot define agents; they can only reference them.

### The token economics (why this saves money at all)

The orchestrator re-reads its whole conversation every turn, including after each worker returns. Delegation pays because it controls what enters that transcript: a worker burns its tokens in a disposable context and hands back a tight brief, so 50k tokens of search noise become 500 tokens of summary, and prompt caching discounts the re-read of everything older. Two costs to respect: spawning has fixed overhead (system prompt + tool definitions load per worker, and multi-agent sessions run roughly 4-7x the raw tokens of single-agent), so tiny tasks are a net loss inline-able in one call; and nesting beyond two layers usually loses to context blindness: each layer only knows what its parent passed down. Anthropic's measurements above say the same thing from the other side. Fan out when the work is exploratory and bulky, stay inline when it's small, and stop at one orchestrator-to-worker layer except when the middle layer genuinely compresses (a researcher fanning out per-source readers).

`for-claude-code/agents/` ships pinned templates: researcher, deep-research, content-writer, bug-investigator, doc-writer, pr-preparer, test-writer, dependency-auditor, adversarial-verifier, and a `_template.md`. The adversarial-verifier pairs with any generator as a generator/verifier split; run the verifier on a different model (or model family, via `codex-run.sh review` or `claude-run.sh review`) than the generator, because different models catch different errors.

## Two Claude logins, one configuration

Claude Code ties its login to the config dir (on macOS a Keychain item named after the dir; the docs say other platforms keep `.credentials.json` inside it), so `/login` inside a session swaps the account for every session on that dir. The [`claude-accounts`](for-claude-code/skills/claude-accounts/SKILL.md) skill gives the second account its own dir instead, filled with symlinks back to `~/.claude`:

```bash
~/.claude/skills/claude-accounts/scripts/setup.sh personal   # creates ~/.claude-personal and a claude-personal launcher
claude-personal auth login                                    # once, in the browser
```

- `claude` and `claude-personal` stay signed in at the same time, with the same settings, CLAUDE.md, skills, agents, hooks, plugins, and local MCP servers. claude.ai connectors come from each account's own claude.ai settings.
- Sessions are shared, so `/exit` and `claude-personal --resume <id>` continues the same conversation on the other account (tested: a session started on one login and resumed on the other recalled its context).
- `alt-run.sh` runs a single headless task on the other login and returns the result file, the same contract as `codex-run.sh`. Agent-tool subagents always run on the caller's login, so this is the way to put a task on the other one.
- `accounts.py segment` adds both logins' 5h and weekly usage to a statusline: `main 5h 48% (4h25m) 7d 16% | personal 5h 0% 7d 0%`. Its only source is the `rate_limits` object Claude Code passes to the statusline: each login's statusline records its own numbers, so it reads no credentials and makes no network calls, and the other login's numbers are as fresh as its last render. Every bucket is parsed as optional; offline tests cover full, partial and null shapes.

Requires `python3`. Tested on macOS with Claude Code 2.1.318 on a Team seat plus a personal Max login.

## Letting Claude compact and switch logins itself

Claude can't run slash commands, so compacting at the right moment and moving a conversation to the other login used to wait on the user. If the session runs in [cmux](https://github.com/manaflow-ai/cmux), a terminal with a socket API, Claude can type those commands into its own pane. The [`session-control`](for-claude-code/skills/session-control/SKILL.md) skill's `session_ctl.py` waits for the idle prompt, types the command, and waits for it to finish. `cmux send` refuses while the prompt holds text the user hasn't sent, so the script waits and retries instead of typing over them.

- **Compacting at a natural break:** `ctx-hint.py`, a UserPromptSubmit hook, reads the last turn's token usage from the transcript and, past 250k, adds a `CONTEXT <n>k` line. Claude then compacts at the end of a turn that finished a piece of work, and passes `/compact` instructions naming the open threads, paths and IDs the summary must keep. Automatic compaction stays as the backstop.
- **Moving to another login:** when the ACCOUNTS line shows `switch=<name>`, a detached run of `session_ctl.py switch <name>` compacts first if context is 200k or more (a bare session already carries about 110k of system prompt and tools), types `/exit`, waits for the process to end, types `claude-<name> --resume <id>` with the original launch flags, and optionally checks the screen for the new account, stopping on a mismatch. It needs an exact session id from the process args or `--session`, never a guess. It double-forks, or `/exit` takes it down with the session.
- **MCP servers mid-session:** editing `~/.claude.json` doesn't load a server into a running session; `session_ctl.py mcp enable <name>` types `/mcp enable` instead, so servers can start off by default and Claude turns one on when a task needs it.

Tested end to end on macOS: a throwaway session compacted, exited, resumed on the second login, and answered the follow-up message. Outside cmux the skill tells the user which commands to type.

## Related

The [Claude Code Playbook](https://www.alecfoster.com/tools/claude-code-playbook) ([repo](https://github.com/alectivism/claude-code-playbook)) is the wider setup this kit came out of: MCP strategy, subagent pinning, hooks, security, and 37 dated lessons.

## For Claude Teams/Enterprise admins (Cowork)

See [`docs/org-instructions-cowork.md`](docs/org-instructions-cowork.md) for a paste-ready organization instruction that propagates a lightweight version of this delegation policy to every member across Chat, Cowork, and Code, plus why an instruction alone isn't sufficient and what the plugin/managed-agent backstop looks like.

## Repo layout

```
for-claude-code/                 install this half into ~/.claude
  skills/cross-model-delegation/   SKILL.md + codex-run.sh + codex-models.sh + codex-guard.sh + agy-run.sh (Gemini) + grok-run.sh, grok-models.py (Grok)
  skills/claude-accounts/          second Claude login: setup.sh, claude-alt.sh launcher, alt-run.sh, accounts.py, tests
  skills/session-control/          cmux-driven /compact, login switch and /mcp toggles: session_ctl.py, ctx-hint.py hook, tests
  agents/                          model+effort-pinned Claude agent templates
for-codex/                       install this half into ~/.codex
  skills/delegate-to-claude/       SKILL.md + claude-run.sh + claude-guard.sh
  agents/                          Codex fan-out roles: luna-leaf (fast tier), terra-ingest (standard tier), sol-reviewer (frontier tier); names are historical, the `# codex-tier:` tag decides
guards/                          agent-guards plugin: six single-file pre-tool checks, hooks for Claude Code and Codex, agy installer, tests
docs/org-instructions-cowork.md  org instruction for Teams/Enterprise admins
docs/claude-md-snippet.md        routing rules for your CLAUDE.md (always-in-context layer)
docs/claude-md-rules.md          general working rules for CLAUDE.md: replies, decisions, writing, verification, safety
docs/agents-md-rules.md          the same rules worded for Codex's AGENTS.md
docs/gemini-md-rules.md          the same rules worded for Antigravity's GEMINI.md
```

The folder says which host. In Claude Code you install `cross-model-delegation`, which reaches three other families (Codex, Gemini and Grok); in Codex you install `delegate-to-claude`, which reaches Claude, and also Gemini and Grok when the Claude Code half is installed beside it (its wrappers run from Codex too).

## Layered enforcement model

1. **Rules (CLAUDE.md)** — always in context; holds the routing policy. See `docs/claude-md-snippet.md`, and `docs/claude-md-rules.md` (plus AGENTS.md and GEMINI.md versions) for the general rules: how replies read, when to ask, banned words, verification and destructive commands. Those three files are generated from one tagged source, so the wording matches across Claude Code, Codex and Antigravity.
2. **Skill** — loaded on demand; holds the long-form detail and the scripts.
3. **Definitions** — agent frontmatter and TOML roles pin model/effort mechanically.
4. **Hook** — blocks the bypass path entirely.

A model reading a rule is compliance; a script owning the flags is determinism. Use both.

## Design principles

The five rules everything here follows from:

1. The LLM classifies; code owns the flags. Determinism comes from shrinking the judgment surface to one enum.
2. Pin the model in the definition, because the orchestrator forgets and inheritance is silent.
3. Bake the return format into the worker, because its report is re-read on every later turn.
4. Delegate for compression, not for tidiness. If the work is small, inline is cheaper than a spawn.
5. Cross-family review beats same-family review. Two models from one family agree on the same mistakes.

## Caveats

Codex model slugs are resolved from the live catalog, but the Gemini class models in `agy-run.sh`, the Grok fallback in `grok-models.py`, the fallback constants in `codex-models.sh`, the pinned Claude IDs in `claude-run.sh`, the prices and benchmark figures above (each table row carries the date it was read), and behaviors like #31814 are point-in-time; re-verify after either CLI updates. The `codex features list` and `codex mcp list` commands are your friends, and don't trust an LLM's self-report of its own tool schema, ours confidently got it wrong in both directions. Verify with `--json` events or A/B tests.

## License

MIT
