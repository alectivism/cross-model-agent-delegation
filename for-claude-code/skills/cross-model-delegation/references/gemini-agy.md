# Gemini via the Antigravity CLI (agy): Neon, Orchestrator, Hydrogen

Google retired the Gemini CLI for consumer accounts on 2026-06-18; the Antigravity CLI (`agy`) replaced it. `agy` runs on a Google AI Pro or Ultra subscription through a Google account login stored in the OS keychain, so a call costs nothing beyond the subscription. Gemini 4 Neon replaced Argon as the wrapper's writing and review model on 2026-11-18, with agy 1.5.12. On agy 1.5.24 (2026-12-06), `agy models` lists Gemini 4 Neon, Gemini 4 Carbon and Gemini 4 Hydrogen at several effort levels, three Orchestrator modes (Neon, Carbon, Argon), and Claude Opus and Sonnet 5.5. It no longer lists standalone Argon or Gemini 3.8 Flash.

## Setup

1. Install the Antigravity CLI from Google's installer, then run `agy` once interactively and sign in with your Google account.
2. `agy models` must list `gemini-4-neon-*` and `gemini-4-hydrogen-*`. agy self-updates on launch; if they are missing, start it once interactively so it updates.
3. Optional: to make sure an API key never takes over, set `security.auth.enforcedType` to `oauth-personal` in `~/.gemini/settings.json` and list any Gemini or Google API-key variables you export under `advanced.excludedEnvVars`. The wrapper also unsets every exported `*_KEY` and `*_TOKEN` variable for its own call.

## Run it

```bash
scripts/agy-run.sh [--session | --resume <id>] [--model <id>] [-C <dir>] [-o <file>] <class> "<full-context prompt>"
```

Options go before the class.

| Class | Model | Use for |
|---|---|---|
| `prose` | Gemini 4 Neon (Medium) | drafting, rewriting, tone and voice critique |
| `review` | Gemini 4 Neon (High) | third-family second opinion on a draft, plan, argument or code |
| `task` | Orchestrator (Neon): Neon plans and judges, Gemini 4 Hydrogen makes the tool calls | multi-step investigation of a `-C` folder (read several files, cross-check, answer); agy can write in that folder, so pass a copy if changes are unacceptable |
| `fast` | Gemini 4 Hydrogen (Low) | extraction, mechanical edits, large-file reads |
| `image` | Gemini 4 Hydrogen (Medium) | images through agy's built-in `generate_image` tool |

`--model <id>` takes any id from `agy models`, for example `gemini-4-neon-xhigh` for the hardest review. The last stdout line is `OUT=<file>`; read it. Exit 1 means the run failed and OUT says why, including agy's own error line (an unknown model id, say), any partial answer, and any actions headless agy denied. The raw JSON (status, token usage, conversation ID) stays at `<OUT>.json`.

Image check (2026-12-06, agy 1.5.24): `image` with `-C` pointing at a scratch folder and a request to save `square.png` there returned a 1024x1024 PNG in 28 seconds. The old class model, `gemini-3.8-flash-medium`, now fails with "not recognized as a known model".

### Follow-ups

Put `--session` before the class on the first call and capture the `SESSION=<id>` line printed before `OUT=`. Later calls pass `--resume <id>` with only the follow-up prompt, keeping the same class, model override and `-C`. Antigravity stores the conversation history itself. One-off calls print no `SESSION` line.

## Choosing a class

- **Writing:** Neon `prose` or `review` is the third-family read on drafts, messaging and published prose, beside a Claude and a Codex run. Keep the final wording with your main model: treat Neon's text as critique or reference.
- **Code:** Codex `review` stays the cross-family code reviewer; Neon `review` is an extra opinion.
- **Investigation:** `task` runs Orchestrator (Neon), which has a fixed thinking level. Hand it a folder with `-C`, or a copy of one (see Permissions).
- **Mechanical work:** Hydrogen always thinks first (about 1k tokens at low effort), so `fast` is not quicker than Flash was on one-line jobs, but it is the stronger model in the same quota group.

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

On 2026-12-06 (agy 1.5.24) the report listed two groups, each with a 5-hour and a weekly bucket and a reset time: "Gemini Models" (Neon, Orchestrator, Hydrogen) and "Claude and GPT models". For scale, on 2026-11-18 three short Neon and Orchestrator calls, about 37k tokens in all, moved the Gemini 5-hour bucket to 1.1% used and the weekly bucket to 1.0%. The wrapper doesn't read this report; run it yourself before a large batch.

## Claude inside agy

agy also serves Claude Opus and Sonnet 5.5 from a separate Claude and GPT pool on the same Google subscription. On 2026-11-06 an Opus call moved only that pool (to 1.7% of its 5-hour bucket for one 8k-token call) while the Gemini pool stayed at 0%, so it is extra capacity, not a share of Gemini's. It is small, and agy gives those models no skills, MCP servers, memory or CLAUDE.md, which doesn't matter for a self-contained review or writing prompt. Use it when your own Claude quota is tight:

```bash
scripts/agy-run.sh --model claude-opus-5-5-medium review "..."
```

## Gotchas the wrapper handles

- `agy -p --model X "prompt"` fails because `-p` takes the next word as its prompt. The wrapper passes `--print="<prompt>"` last, which also keeps a prompt starting with `-` from being read as a flag.
- `--output-format json` returns `status`, `response`, `conversation_id`, `denied_actions` and token `usage`, but not the model that served the call. agy's log (`~/.gemini/antigravity-cli/log/`) records `Resolving model <id>` if you need to check.
