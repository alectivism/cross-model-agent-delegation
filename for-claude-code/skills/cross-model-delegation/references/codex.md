# Codex in detail

Checked on codex-cli 0.180.0, 2026-12-30, unless a line says otherwise.

## How a model is chosen

`codex-run.sh` never names a model. Each class has a tier, and `codex-models.sh` looks the tier up in the model list Codex downloads for itself (`~/.codex/models_cache.json`).

| Tier | What it takes | On 2026-12-30 |
|---|---|---|
| `frontier` | newest listed Astra (`CODEX_FRONTIER_FAMILY`) | `gpt-6.3-astra` |
| `standard` | newest listed Sol (`CODEX_STANDARD_FAMILY`), else frontier | `gpt-6.2-sol` |
| `fast` | newest listed Luna (`CODEX_FAST_FAMILY`), else standard | `gpt-6-luna` |

- It goes by family name and version, not by the list's `priority`. That number is the order of the model picker. In September 2026 it put a Sol above the Astra.
- A new model shows up only when your CLI is new enough, so update Codex when OpenAI announces one.
- `codex-models.sh check` prints the list, the three picks, and whether the agents in `~/.codex/agents` still name current models. `sync-agents` updates the ones that carry a `# codex-tier:` line.
- `--model <slug>` or `CODEX_MODEL` names a model for one call, for example to repeat an old run.
- With no list or no `jq`, built-in names are used and stderr says `source=FALLBACK`.

**What they cost,** in Codex credits per million tokens in and out: Astra 6.3 200 / 1,000, Sol 6.2 50 / 250, Luna 6 2.5 / 12.5 ([Codex pricing](https://learn.chatgpt.com/docs/pricing), 2026-12-30).

## Options

| Option | Notes |
|---|---|
| `--escalate` | `commit` to medium effort; `implement`, `explore`, `ingest` and `prose` to the frontier model; `review` to high; `hardest` to xhigh |
| `--effort <level>` | `low` to `max`, or `ultra`. A level the model doesn't have is stepped down, and stderr says so |
| `--write` | lets a read-only class edit files in the `-C` folder |
| `--web` | live web search |
| `--apps <a,b>` | only the read-only tools of these ChatGPT connectors. `--list-apps` prints the names. Pasting the data into the brief is better when you can |
| `--schema <file>` | a JSON Schema for the answer. OUT then holds strict JSON |
| `--img <file>` | attach a picture, once per file. Good for tables and charts that lose their layout as text |
| `--verbosity low\|medium\|high` | length of the answer, separate from effort |
| `--priority`, `--standard` | the Fast service tier on, or off for one call |
| `--session`, `--resume <id>` | keep and continue a conversation; needs `jq` |

**The Fast service tier** uses 2 times the included usage on GPT-6.3 Astra, 6.2 Astra and 6.2 Sol, and 2.5 times on older models ([Codex pricing](https://learn.chatgpt.com/docs/pricing), 2026-12-30). OpenAI has run promotions on some plans, so check yours before you set `CODEX_PRIORITY=1`.

## What the wrapper switches off, and how it knows

Your configuration isn't loaded, so no MCP servers and no plugins. ChatGPT apps, plugins, computer use, browser use and web search are each switched off as well. Before it sends anything, the wrapper asks `codex features list` with the same flags. If a feature that should be off reads as on, it stops with exit 3 and sends nothing.

Codex also runs with approvals off (`approval_policy="never"`): a command its sandbox blocks fails, and nothing asks to run it outside.

Every exported variable whose name ends in `_KEY` or `_TOKEN` is removed for the run, so an API key in your shell can't move it from your ChatGPT plan to API billing.

## How much effort

- OpenAI's own defaults are `low` for GPT-6.3 Astra, 6.2 Astra and 6.1 Terra, and `medium` for the other listed models. The wrapper names an effort on every call.
- **Sol barely changes with effort.** On 23 coding tasks, 6.2 Sol scored 88.4 at low and 89.0 at xhigh ([VulcanBench](https://vulcanbench.com/benchmarks/swe-v4-gemini4-neon-v332.html), 2026-11-21). If Sol isn't good enough, change the model, not the effort.
- **High pays off on changes that touch several layers at once.** On 26 such tasks GPT-5.5 passed 21 at medium and 25 at high ([Stet](https://www.stet.sh/blog/gpt-55-codex-graphql-reasoning-curve), 2026-05, one run each).
- **More can be worse.** GPT-5 at high passed no more tasks than at medium and left more static-analysis issues per task ([Sonar](https://www.sonarsource.com/blog/how-reasoning-impacts-llm-coding-models/), 2025-09).

## Sub-agents inside Codex

Codex can start its own sub-agents in any run. Ask for them plainly: "Start one luna-leaf agent per file, wait for all of them, then combine the results." Roles are files in `~/.codex/agents`. The `delegate-to-claude` plugin has three to copy.

- Sub-agents work in the same sandbox as the run that started them. A `sandbox_mode` in a role file doesn't change that. For a reviewer that must not write, use a separate `codex-run.sh review`.
- GPT-6 models hide the model and effort settings from the tool that starts sub-agents, so every sub-agent would run on the parent's model ([openai/codex#31814](https://github.com/openai/codex/issues/31814)). The wrapper passes the two settings that show them again.
- `--effort ultra` is top-level reasoning plus Codex deciding by itself when to start sub-agents. Use it for work that splits up, not for "more thinking". It costs the run plus everything the sub-agents use. Luna doesn't have it.

## Images

Codex's built-in `image_gen` tool makes and edits pictures on your ChatGPT plan. Tested 2026-12-30: one `implement` run made a 1254 x 1254 PNG in 37 seconds. You can't choose the model, quality or size. Codex keeps the original in `~/.codex/generated_images`, so tell it to copy the picture into your folder.

## When something goes wrong

| What you see | What it means |
|---|---|
| exit 3, `HEADLESS CHECK FAILED` | your Codex version changed a feature's name or default. Nothing was sent. Update this plugin |
| exit 3, one sentence about the quota | `CODEX_QUOTA_GATE=1` is set and Codex is nearly out. `CODEX_ALLOW_TIGHT=1` sends it anyway |
| `Not inside a trusted directory` | a run that can write needs a git repository |
| `Selected model is at capacity` | OpenAI is busy. Codex tries again by itself, which can take minutes. `--model` names another one |
| `out of credits` or a usage limit | the plan is used up until its reset. Use Claude or Gemini |
| a raw `codex exec` hangs in the background | it waits for input. The wrapper closes its input |

`scripts/codex-guard.sh` is an optional `PreToolUse` hook that blocks raw `codex exec` and names the wrapper. `CODEX_RAW=1` in front of a command lets it through.
