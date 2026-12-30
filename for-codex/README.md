# Delegate to Claude (for Codex)

Lets Codex hand a task to Claude Code and read the answer: a second opinion from another model family, a code change, a long read. It uses your Claude subscription.

## Install

In Codex:

```bash
codex plugin marketplace add alectivism/cross-model-agent-delegation && codex plugin add delegate-to-claude@cross-model-agent-delegation
```

Start a new Codex session afterwards. In Claude Code, if you want the skill there too: `claude plugin install delegate-to-claude --marketplace alectivism/cross-model-agent-delegation` (Claude Code 2.1.275 or later). For the skill alone in any agent: `npx skills add alectivism/cross-model-agent-delegation --skill delegate-to-claude`.

You also need [Claude Code](https://code.claude.com/docs/en/setup), signed in (`claude auth login`), and `python3`.

Claude Code can't reach its login from inside Codex's workspace sandbox: run there, `claude-run.sh` reports `Not logged in` even when you are signed in. So Codex asks to run the wrapper outside the sandbox. Say yes, or allow `claude-run.sh` in your Codex rules.

## Use

Ask Codex in plain words: "ask Claude to review this diff", "have Claude's hardest class look at this bug". Or run it yourself, from the skill's folder:

```bash
scripts/claude-run.sh review "Here is a plan and its context: ... Find what is wrong with it."
scripts/claude-run.sh implement -C ~/acme-site "In src/form.js, make the email field required. Add a test."
scripts/claude-run.sh --help
```

Six classes choose the model and effort. The wrapper pins full model IDs (`claude-haiku-5-5`, `claude-sonnet-5-6`, `claude-opus-5-6`), so an alias change can't move a class silently.

| Class | Model / effort | Tools | For |
|---|---|---|---|
| `commit` | Haiku / low | read-only | commit messages, renames, trivial mechanical work |
| `implement` | Sonnet / high | write (`acceptEdits`) | small, fully specified code changes |
| `explore` | Sonnet / medium | read-only | ambiguous work that needs repo exploration or judgment |
| `ingest` | Haiku / medium | read-only | long-context, read-heavy extraction |
| `review` | Sonnet / high | read-only | adversarial review, verdicts, architecture |
| `hardest` | Opus / high | read-only | after a cheaper class failed |

`--escalate` moves one rung up, `--effort` changes effort and keeps the model, `--session` and `--resume <id>` hold a follow-up conversation, `--login <name>` runs on a second Claude login, `--no-tools` gives the worker no tools (for a prompt that holds text from strangers), and `--budget` sets the spending limit. Claude Code refuses to resume a session another account started; `--allow-account-switch` allows it and sends the whole conversation to the login used here. The rest is in [SKILL.md](skills/delegate-to-claude/SKILL.md).

## What it runs, sends, and writes

- **`claude-run.sh`** starts `claude -p` once. Your prompt, and any file the worker opens, goes to Anthropic under your Claude login. It writes the answer to a file only you can read, in your temp folder or where `-o` says. With `--session`, Claude Code also saves the conversation in its usual place. API keys in your shell are not passed on.
- **`implement` and `--write`** let the worker edit files in the folder you give it without asking. Every other class can only read.
- **A run stops at $20 of API-price usage** unless you change it with `--budget` or `CLAUDE_RUN_BUDGET_USD`.
- **`claude-guard.sh`** does nothing until you register it. It reads each shell command Codex is about to run, sends nothing, and blocks raw `claude -p`.

Nothing here reads a login token, and nothing runs in the background.

## Optional: the guard

It blocks raw `claude -p` in Codex's shell calls and names the wrapper instead. Add it to `~/.codex/hooks.json` with the full path to the script. Then start Codex, open `/hooks` and trust it, or Codex skips it:

```json
{
  "hooks": {
    "PreToolUse": [
      { "matcher": "^Bash$", "hooks": [{ "type": "command", "command": "/full/path/to/skills/delegate-to-claude/scripts/claude-guard.sh", "timeout": 5 }] }
    ]
  }
}
```

It needs `jq`. Put `CLAUDE_RAW=1` in front of a command to let it through.

## Optional: agent templates

`agents/` has three Codex agents to copy to `~/.codex/agents/`. Their names come from the models they first ran on; the `model` line inside each says what they run on now.

| Agent | Runs on | For |
|---|---|---|
| `luna-leaf` | the fast tier | small, fully specified tasks |
| `terra-ingest` | the standard tier | reading and extracting from many files |
| `sol-reviewer` | the strongest tier | adversarial review |

`codex-models.sh sync-agents` in the `cross-model-delegation` plugin updates their model lines when OpenAI ships new models.

## What the Claude side cost to get right

Each of these was found by running it (first verified 2026-07-27 on Claude Code 2.1.220):

- **`--model haiku` ran Sonnet 5:** on 2.1.220 `haiku` wasn't a documented alias and fell through to Sonnet, so a Haiku call billed at Sonnet with nothing in the output saying so. Proof is in `--output-format json`, under `modelUsage`. By 2.1.286 (re-checked 2026-09-30) the aliases resolved to their own families, and since 2.1.293 `haiku` means Haiku 5.5 on the Anthropic API ([docs](https://code.claude.com/docs/en/model-config)). The wrapper still pins full IDs.
- **`--strict-mcp-config` took a fully loaded machine from 123 tools to 29 built-ins:** those 94 tool schemas load every turn otherwise.
- **`--bare` is a trap:** it looks like Codex's `--ignore-user-config`, but it also forces auth to `ANTHROPIC_API_KEY` or an `apiKeyHelper` and never reads OAuth or the keychain. On a subscription it either fails or bills the API.
- **The prompt must go on stdin:** `--tools`, `--add-dir`, `--allowedTools`, and `--mcp-config` take several values, so a prompt at the end is swallowed as one more. The symptom is `Input must be provided either through stdin or as a prompt argument` when you passed one.
- **Plan mode is the wrong lock for a worker:** `--permission-mode plan` blocks writes, including through Bash, but brings the interactive framing along: workers write plan documents into `~/.claude/plans/` and end on "shall I proceed?". Dropping Bash from the allowlist is the stronger lock and the quieter one. A `review` worker asked to overwrite a file declines in one line and the file is untouched.
- **There is no `-C`:** the CLI has no working-folder flag, so the wrapper changes folder and passes `--add-dir`.

So `claude-run.sh` passes `--strict-mcp-config` and `--disable-slash-commands`, full model IDs, a read-only tool list with no shell, the prompt on stdin, no `ANTHROPIC_API_KEY`, and a system prompt that asks for an answer rather than an offer of next steps.

## Remove it

```bash
codex plugin remove delegate-to-claude@cross-model-agent-delegation
```

If you added the guard to `~/.codex/hooks.json`, take that entry out too.

## Tests

`python3 -m unittest discover -s skills/delegate-to-claude/tests` uses a fake `claude`: no network, no login.
