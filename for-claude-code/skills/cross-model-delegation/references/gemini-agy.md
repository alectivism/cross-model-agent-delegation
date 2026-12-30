# Gemini through the Antigravity CLI (`agy`)

`agy` is Google's command line for Antigravity. It replaced the Gemini CLI for personal accounts in June 2026. It runs on a Google AI Pro or Ultra plan through your Google sign-in, so a call costs nothing on top of the plan. Checked on agy 1.6.6, 2026-12-30, unless a line says otherwise.

## Setup

1. [Install the CLI](https://antigravity.google/docs/cli/install), then start `agy` once and sign in.
2. `agy models` should list `gemini-4-neon-*`, `gemini-helium-*` and, on a paid plan, `gemini-4-carbon-*`. A class whose model isn't listed fails with agy's "not recognized" message. agy updates itself when you start it.

The wrapper removes every exported `*_KEY` and `*_TOKEN` variable for its call, so an API key can't take over the billing.

## Run it

```bash
scripts/agy-run.sh [--session | --resume <id>] [--escalate] [--model <id>] [-C <dir>] [-o <file>] <class> "<full brief>"
```

Options go before the class.

| Class | Model | `--escalate` | Use for |
|---|---|---|---|
| `review` | Neon (Medium) | Neon (High) | second opinion on a draft, plan, argument or code |
| `prose` | Neon (Medium) | Neon (High) | another draft, tone critique |
| `task` | Orchestrator (Neon) | Orchestrator (Carbon) | several steps over a `-C` folder: read files, compare, answer |
| `fast` | Helium (Low) | Helium (Medium) | extraction, mechanical edits, big files |
| `image` | Neon (Medium) | Neon (High) | pictures |
| `hardest` | Carbon (High) | none | two reviewers disagree on a blocking point, or one last red team before something you can't undo |

`--model <id>` takes any id from `agy models` and wins over `--escalate`. Exit 1 means the run failed, and OUT says why, with any partial answer and any action agy refused. The raw result, with token counts, is at `<OUT>.json`.

**Follow-ups:** `--session` prints `SESSION=<id>`. Pass it back with `--resume <id>`, the same class, `-C`, and `--escalate` or `--model`. Without them the follow-up runs on the class's normal model.

## Which model when

- **Neon** is the middle of the Gemini 4 family and Google's default in Antigravity. Google recommends it for structured writing, grounded analysis and multi-step work ([announcement](https://blog.google/innovation-and-ai/models-and-research/gemini-models/introducing-gemini-4-neon/)). Medium is enough: on 23 coding tasks it scored 87.5 at medium, 87.9 at high and 87.7 at xhigh, and xhigh cost about half as much again as high ([VulcanBench](https://vulcanbench.com/benchmarks/swe-v4-gemini4-neon-v332.html), 2026-11-21).
- **Carbon** is Google's strongest model. It draws on the same quota as Neon and Helium and uses several times more of it per task. Running it on every code review can use up the 5-hour allowance within hours, and then every Gemini class stops.
- **Orchestrator** is one conversation with two models: a planner that explores, plans and checks, and an executor that does the searches, edits and tests. The planner is Neon, or Carbon with `--escalate`. Google's default executor is Helium, with Hydrogen as the fallback ([model page](https://antigravity.google/docs/models/)).
- **Helium** is the quick model for well-defined work. **Hydrogen** is the one before it, still available through `--model`.
- For scale, API prices per million tokens in and out are $3 / $15 for Neon, $4 / $20 for Carbon, and $1.50 / $7.50 for Helium and Hydrogen ([pricing](https://ai.google.dev/gemini-api/docs/pricing)). On a plan you spend quota, not dollars.

## What a run can reach

agy without a custom agent loads your own agy rules, skills and MCP servers, and follows your own permission settings. The wrapper doesn't want either, so it defines a small agent for each run and sets two permissions for that run only.

- **Without `-C`:** a new empty folder. It can read what is in the folder and search the web. No shell, no edits.
- **With `-C`, and always for `image`:** a shell and file edits too. It can change anything in that folder, so pass a copy when it must not. On macOS a write outside the folder failed with "operation not permitted". That was not tested on Linux.
- **It sees** your brief, the folder and, with `--resume`, its own earlier turns. Nothing of the conversation that called it.
- **Leaving out your own rules and tools also made it cheaper:** a one-line call went from 24,000 to 5,400 input tokens on one setup.

Its web search returns summaries, not whole pages.

## Images

The class model writes the brief and checks the result. The picture itself comes from a fixed image model, Nano Banana Pro on Google's model page. `--escalate` can improve the brief, not the pixels. Pass `-C` with the folder to save in, and give a file name. Tested 2026-12-30: a 1024 x 1024 PNG in 23 seconds.

## Quota

`agy usage` prints what is left without a model call: a 5-hour and a weekly limit for the Gemini models, and a separate pair for the Claude and GPT models. `scripts/quota.py` reads the same report.

## Claude inside agy

agy also serves Claude Opus and Sonnet 5.5 from its own Claude and GPT quota. That is separate from the Gemini quota and from your Claude plan. Use it for a self-contained review when your Claude plan is nearly used up:

```bash
scripts/agy-run.sh --model claude-opus-5-5-high review "..."
```

## Inside another sandbox

agy needs the network and writes its history under `~/.gemini`, so it can't run inside Codex's workspace sandbox. There the wrapper exits 1 and OUT holds agy's error. Run it outside that sandbox.
