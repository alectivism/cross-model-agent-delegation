# Gemini via the Antigravity CLI (agy): Neon, Carbon, Orchestrator, fast tier

Google retired the Gemini CLI for consumer accounts on 2026-06-18; the Antigravity CLI (`agy`) replaced it. `agy` runs on a Google AI Pro or Ultra subscription through a Google account login stored in the OS keychain, so a call costs nothing beyond the subscription. On agy 1.5.25 (2026-12-06), `agy models` lists Gemini 4 Neon (low to xhigh), Gemini 4 Carbon (low to high), Gemini 4 Hydrogen (low to xhigh), three Orchestrator modes (Neon, Carbon and Argon), and Claude Opus and Sonnet 5.5. Standalone Argon and Gemini 3.8 Flash are gone: 9to5Google reported on 2026-11-23 that both would leave Antigravity on 2026-11-30, and agy 1.5.24 no longer listed them.

## Setup

1. Install the Antigravity CLI from Google's installer, then run `agy` once interactively and sign in with your Google account.
2. `agy models` must list `gemini-4-neon-*` and `gemini-helium-*`. `gemini-4-carbon-*` needs paid AI Pro, Ultra or Enterprise; without it, `hardest` and `--escalate` on `review`, `task` and `image` fail with agy's "not recognized" error. agy self-updates on launch; if a model is missing, start it once interactively so it updates.
3. Optional: to make sure an API key never takes over, set `security.auth.enforcedType` to `oauth-personal` in `~/.gemini/settings.json` and list any Gemini or Google API-key variables you export under `advanced.excludedEnvVars`. The wrapper also unsets every exported `*_KEY` and `*_TOKEN` variable for its own call.

## Run it

```bash
scripts/agy-run.sh [--session | --resume <id>] [--escalate] [--model <id>] [-C <dir>] [-o <file>] <class> "<full-context prompt>"
```

Options go before the class.

| Class | Model | `--escalate` | Use for |
|---|---|---|---|
| `prose` | Neon (Medium) | Neon (High) | drafting, rewriting, tone and voice critique |
| `review` | Neon (High) | Carbon (High) | third-family second opinion on a draft, plan, argument or code |
| `hardest` | Carbon (High) | (top rung) | the hardest reasoning: a consequential verdict, long multi-constraint analysis, security or science questions |
| `task` | Orchestrator (Neon): Neon plans and judges, Hydrogen makes the tool calls | Orchestrator (Carbon) | multi-step investigation of a `-C` folder (read several files, cross-check, answer); agy can write in that folder, so pass a copy if changes are unacceptable |
| `fast` | fast tier: Helium (Low) | Helium (Medium) | extraction, mechanical edits, large-file reads |
| `image` | Neon (Medium) | Carbon (High) | images: the model writes the brief, agy's image tool renders it |

`--model <id>` takes any id from `agy models`, for example `gemini-4-neon-xhigh`, and wins over `--escalate`. The last stdout line is `OUT=<file>`; read it. Exit 1 means the run failed and OUT says why, including agy's own error line (an unknown model id, say), any partial answer, and any actions headless agy denied. The raw JSON (status, token usage, conversation ID) stays at `<OUT>.json`.

### Follow-ups

Put `--session` before the class on the first call and capture the `SESSION=<id>` line printed before `OUT=`. Later calls pass `--resume <id>` with only the follow-up prompt, keeping the same class, `--escalate` or `--model`, and `-C`: a resume without `--escalate` sends the follow-up to the class's default model. Antigravity stores the conversation history itself. One-off calls print no `SESSION` line.

## Which model when

Google's model guide ([antigravity.google/docs/models](https://antigravity.google/docs/models/), read 2026-12-06) recommends Orchestrator for most development work, Neon or Carbon alone when every step needs deep reasoning, and Hydrogen for fast, well-defined work. The wrapper follows it, with Neon as the default:

- **Neon is the default:** Google released it on 2026-11-18 as the middle of the Gemini 4 family and made it the default for new Antigravity conversations. Google positions it for structured writing, grounded analysis and multi-step agent work, reports its lowest fabrication rate yet in internal Antigravity testing, and puts its cost per task 32% below Carbon's at High ([Neon announcement](https://blog.google/innovation-and-ai/models-and-research/gemini-models/introducing-gemini-4-neon/)). `prose`, `review` and `image` run on Neon, and Neon plans for `task`.
- **Carbon for the hardest calls only:** Carbon is Google's strongest model, built for long-horizon engineering, scientific reasoning and cybersecurity. It reached paid API, Enterprise and Ultra on 2026-11-10 ([Carbon launch](https://blog.google/innovation-and-ai/models-and-research/gemini-models/gemini-4-carbon-now-available/)) and paid AI Pro on 2026-11-23 ([9to5Google](https://9to5google.com/2026/11/23/antigravity-gemini-4-carbon/)). It draws from the same Gemini quota as Neon and Hydrogen and costs more of it per task. One unofficial tracker estimates about 4 times Neon's quota per token ([Wokey](https://wokey.ai/antigravity-limits), a reseller, data to 2026-12-05; unverified). Reach for it through `hardest` or `--escalate` when a wrong answer would be costly.
- **Hydrogen for mechanical work:** Released 2026-11-12 as the fast execution tier, recommended for scripts, focused tests, dependency updates, boilerplate and docs ([Hydrogen announcement](https://blog.google/innovation-and-ai/models-and-research/gemini-models/introducing-gemini-4-hydrogen/)). It is Orchestrator's default executor; since Gemini Helium reached general availability on 2026-12-18, the `fast` class runs Helium instead. Hydrogen always thinks first (about 1k tokens at low effort), so it isn't quicker than Flash was on one-line jobs.
- **Orchestrator for multi-step work:** one conversation in which a planner explores, writes a plan and reviews, and an executor runs the searches, edits and tests, handing back when the plan needs revision. Google measured Carbon planning with Hydrogen executing at 24% less quota and 19% less time than Carbon alone ([Antigravity blog](https://antigravity.google/blog/gemini-4-hydrogen-in-google-antigravity/)). `task` runs Orchestrator (Neon); `--escalate task` runs Orchestrator (Carbon), the Carbon planner, for the hardest multi-step investigations.
- **Argon is retired:** agy 1.5.25 still lists `gemini-pro-orchestrator-argon`, but standalone Argon left consumer Antigravity on 2026-11-30. The wrapper doesn't use it.

Pick by the work, not the model's rank: Codex `review` stays the primary cross-family code reviewer, and a Neon `review` beside it is an extra opinion.

### Orchestrator's planner and executor

In interactive agy, the `/model` Orchestrator row picks the planner and executor and each one's thinking effort, saved under `"orchestrator"` in `settings.json` (agy 1.5.x changelog). Choosing the same model and effort for both runs a single agent. agy's built-in role list (1.5.25) allows Neon, Carbon, Argon or Claude Opus 5.5 as planner, and Hydrogen, Neon or Claude Sonnet 5.5 as executor. The wrapper uses the two named modes, Orchestrator (Neon) and Orchestrator (Carbon), and doesn't set the pair itself: the settings format is undocumented, and a headless run's log names only the Orchestrator mode, not the executor that ran, so an override can't be checked. `--effort` doesn't apply to Orchestrator; its default effort for both roles is high.

## Images

agy hands image requests to a built-in `image-generator` subagent that writes the final prompt, checks the result and retries up to three times. The renderer is fixed: Google's model guide names Nano Banana 2 (Gemini 3.1 Flash Image) as the image model and offers no switch, and `agy models` lists no image models. The class model only decides when to call the tool and writes the brief, so Carbon doesn't make better pixels than Neon; it can only write a more careful brief. Nano Banana Pro and Nano Banana 2.1 are available through Google's paid API, not through agy.

Image checks (agy 1.5.24 and 1.5.25, 2026-12-06), each with `-C` pointing at a scratch folder and a request to save a PNG there:

- **Neon (Medium), the `image` class model:** a 1024x1024 PNG in 33 seconds (about 21k tokens, agy 1.5.25).
- **Hydrogen (Medium), the previous class model:** a 1024x1024 PNG in 28 seconds (agy 1.5.24).

The old class model, `gemini-3.8-flash-medium`, now fails with "not recognized as a known model".

## Permissions

Verified on agy 1.5.12 (2026-11-18 and 2026-11-23): headless agy reads and writes freely inside its working directory and denies writes outside it, reporting each as a `denied_action`. An escape to `../` was denied.

- **Default runs are read-only in practice:** The wrapper's default working directory is a fresh `mktemp` folder under `$TMPDIR` (`/var/folders/...` on macOS, a symlink into `/private/var`). Every write there was denied across about 10 runs.
- **A `-C` folder is writable:** In a home subfolder and under `/private/tmp`, agy wrote files without asking. Pass `-C` only for a folder agy may change, or hand it a copy.
- **Grants don't change this:** Neither `permissions.allow` entries passed with `--settings` nor the `trustedWorkspaces` list made a difference; the trust lists govern interactive prompts only.
- **Why the default folder is empty:** On 2026-11-17 a run started in `/tmp` read another session's file there.

agy sees only the prompt, its working folder and, on `--resume`, its own earlier turns: none of the calling conversation, MCP servers, skills or memory. Its browser subagent doesn't run on macOS, and its web search returns index summaries, not full pages.

## Quota

agy 1.1.11 and later print their own quota report with no model call:

```bash
agy -p /usage --output-format json
```

On 2026-12-06 (agy 1.5.24) the report listed two groups, each with a 5-hour and a weekly bucket and a reset time: "Gemini Models" (Neon, Carbon, Orchestrator, Hydrogen) and "Claude and GPT models". For scale, on 2026-11-18 three short Neon and Orchestrator calls, about 37k tokens in all, moved the Gemini 5-hour bucket to 1.1% used and the weekly bucket to 1.0%. The wrapper doesn't read this report; run it yourself before a large batch, and before a run of Carbon calls.

## Claude inside agy

agy also serves Claude Opus and Sonnet 5.5 from a separate Claude and GPT pool on the same Google subscription. It is extra capacity, not a share of Gemini's, and it doesn't touch your own Claude plan. On an AI Ultra plan on 2026-12-06, one `--model claude-opus-5-5-medium review` call (9.7k tokens, 4 seconds) moved that pool from 0% to 0.19% of its week and 0.36% of its 5-hour bucket, while the Gemini pool stayed at 0.92% and 1.87%. On AI Pro (2026-11-06) a similar 8k-token call took 1.7% of the 5-hour bucket. agy gives those models no skills, MCP servers, memory or CLAUDE.md, which doesn't matter for a self-contained review or second opinion. Use it when your own Claude quota is tight:

```bash
scripts/agy-run.sh --model claude-opus-5-5-medium review "..."
```

## Gotchas the wrapper handles

- `agy -p --model X "prompt"` fails because `-p` takes the next word as its prompt. The wrapper passes `--print="<prompt>"` last, which also keeps a prompt starting with `-` from being read as a flag.
- agy needs the network and writes logs and history under `~/.gemini`, so it cannot run inside a sandbox that blocks either, such as Codex's workspace sandbox. There the wrapper exits 1 and OUT points to agy's error ("operation not permitted"). Run it outside that sandbox, or with escalated permissions.
- `--output-format json` returns `status`, `response`, `conversation_id`, `denied_actions` and token `usage`, but not the model that served the call. agy's log (`~/.gemini/antigravity-cli/log/`) records `Resolving model <id>` if you need to check.
