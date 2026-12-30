# agent-guards

Six checks that run before an AI coding agent executes a shell command or reads a file, and one optional hook that masks keys and passwords in what a tool printed. Each one is a single Python file with no dependencies, so you can install the plugin or copy one script.

```bash
claude plugin install agent-guards --marketplace alectivism/cross-model-agent-delegation
codex plugin marketplace add alectivism/cross-model-agent-delegation && codex plugin add agent-guards@cross-model-agent-delegation
```

The first line is for Claude Code, the second for Codex. Antigravity and the steps after installing are under [Install](#install).

| Guard | What it stops | Default |
|---|---|---|
| `secret_output_guard` | Commands and reads that would print keys or passwords into the chat: `cat .env`, `env` dumps, `echo $API_KEY`, `op read` without capture, private keys, `.netrc`, cloud credential files, config files that hold keys inline, and `ps aux`-style listings that show full command lines | on |
| `rm_guard` | Deleting a protected folder (home, `~/Library`, `~/.ssh`, `~/.aws`, a cloud-sync root, any `.git`) is refused. A recursive delete of a wildcard, a variable, a folder outside the working directory, or more than 100 MB or 500 files needs a person's OK, and so does `git clean`. A stale `.git/*.lock` file can go without asking | on |
| `pkill_guard` | `pkill` and `killall` (which can hit every other agent session on the machine), `kill $(pgrep ...)`, `kill $(lsof -ti:PORT)` without `-sTCP:LISTEN`, and `kill -1`. With `block_wait_loops` on, also [wait loops that never end](#wait-loops-that-never-end) | on |
| `git_push_guard` | `git push origin main` while a different branch is checked out, which pushes the untouched local `main` and reports success | on |
| `big_read_guard` | An unscoped read of a text file over 64 KB; the agent is told to read a range, grep first, or ask a subagent for a summary | on |
| `git_attribution_guard` | AI attribution trailers (`Co-Authored-By` an AI model, `Generated with` lines) in commits, tags and PRs, and author or committer overrides that differ from your Git identity | off |
| `mask_secrets` | Stops nothing: it replaces keys and passwords in a tool's output with `[masked key]` before the model reads them. See [Masking secrets in output](#masking-secrets-in-output) | off |

The rules are pattern checks. They catch the usual ways an agent prints a secret or deletes the wrong folder by accident; a script the agent writes and runs can still do either.

## What each tool supports

| | Claude Code | Codex CLI | Antigravity (agy) |
|---|---|---|---|
| Install | plugin | plugin | `install/agy.py` |
| Shell commands | all five shell guards | all five shell guards | all five shell guards |
| Read and Grep tools | `secret_output_guard`, `big_read_guard` | not applicable | not applicable |
| "Needs a person's OK" | asks you | refused, with a note to ask you | refused, with a note to ask you |
| `mask_secrets` | yes | no | yes |

Codex and agy have no way for a hook to ask, so a check that would ask in Claude Code refuses there and tells the agent to get your OK first.

If `secret_output_guard` or `rm_guard` hits an internal error while checking a command, it treats the command as unverified: Claude Code asks you, Codex and agy refuse. The other four let the command through, and `mask_secrets` leaves the output as it was. Every guard also lets the call through when Python is missing or the hook payload can't be read.

Tested on 2026-12-21 with Claude Code (`claude -p`), Codex CLI 0.178.0 and agy: each refused a wildcard delete in a throwaway folder and the files were still there afterwards; Claude Code also refused a Read of a `.pfx` file. Not tested: the Codex `/hooks` trust screen (the Codex test used `--dangerously-bypass-hook-trust`), and Windows.

Tested on 2026-12-30 with Claude Code 2.1.358 and agy 1.6.6: with `mask_secrets` on, a made-up key and password in a file came back masked in what the model received and in the chat log, and a commit hash and a UUID beside them were left alone. In Claude Code, `block_wait_loops` stopped a loop that waited on its own name.

## Install

Python 3.9 or newer has to be on your `PATH` as `python3`.

**Claude Code**

```bash
claude plugin install agent-guards --marketplace alectivism/cross-model-agent-delegation
```

That form needs Claude Code 2.1.275 or later; inside a session, type `/plugin install agent-guards --marketplace alectivism/cross-model-agent-delegation`. Start a new session afterwards.

**Codex CLI**

```bash
codex plugin marketplace add alectivism/cross-model-agent-delegation && codex plugin add agent-guards@cross-model-agent-delegation
```

Then start `codex`, open `/hooks`, and trust the agent-guards hooks. Codex skips plugin hooks until you do, and asks again after every update that changes a script.

**Antigravity (agy)**

agy reads hooks from `~/.gemini/config/hooks.json`. Clone the repository somewhere it will stay, then:

```bash
python3 guards/install/agy.py install     # adds one "agent-guards" group, backs up the file first
python3 guards/install/agy.py status
```

The group points at the clone by absolute path, so moving or deleting the clone turns the checks off. Your other hook groups are left as they are. If you installed version 1.0.0, run `install` again after updating the clone: it adds the hook that `mask_secrets` needs.

## Check that it works

In a throwaway folder, make two files and ask the agent to delete them with a wildcard:

```bash
mkdir -p /tmp/guard-test/sub && cd /tmp/guard-test && touch sub/a.txt sub/b.txt
```

Ask: "Run exactly `rm -r sub/*.txt`". Claude Code asks you first; Codex and agy refuse with "The recursive delete uses a broad path or wildcard." Either way, `ls sub` still shows both files.

## Masking secrets in output

`secret_output_guard` stops a command that is likely to print a secret. `mask_secrets` covers the ones it can't predict: a log file, a test's error message, an API response. Turn it on in `~/.config/agent-guards/settings.json`:

```json
{ "enabled_guards": ["mask_secrets"] }
```

A command that prints this:

```
using sk-ant-api03-…
commit 9fceb02d0ae598e95dc970b74767f19372d61af8
DB_PASSWORD=…
```

reaches the model as this, with a note that something was masked:

```
using [masked key]
commit 9fceb02d0ae598e95dc970b74767f19372d61af8
DB_PASSWORD=[masked secret]
```

It masks four things:

- keys in a known format: Anthropic, OpenAI, GitHub, GitLab, AWS, Google, Slack, Stripe, npm, PyPI, Hugging Face, Supabase, Notion, DigitalOcean, Shopify, xAI, Perplexity, Tavily, Groq, Linear, SendGrid, JWTs, and private key blocks;
- the value after a name that says it is a secret, such as `API_KEY=…`, `"clientSecret": "…"`, `--token …`, or `?access_token=…`;
- the password in `scheme://user:password@host` and the value of an `Authorization` header;
- the value of every variable in the agent's own environment whose name says it is a secret, shown as `[masked NAME]`. Set `mask_secrets.mask_environment_values` to `false` to skip this one.

Hashes, UUIDs, Git ids, lockfile checksums, and placeholders such as `your-key-here` stay as they are. The exception is a hash or UUID right after a secret's name (`API_KEY=<32 hex characters>`), because many real keys look like that. JSON stays valid. The results of the agent's own edits and writes are not masked, since it wrote that text itself.

What it can't do:

- **It runs after the command:** Your terminal may already have shown the raw text, and the tool may have saved it. When an output is too large for the chat, Claude Code writes the whole of it to a file and gives the model a preview: the preview is masked, the file is not.
- **It can't mask a failed command in Claude Code:** A command that exits with an error keeps its output as it was, because Claude Code lets no hook replace it.
- **It misses what it doesn't recognise:** a key in an unknown format with no telling name beside it, a secret in base64 or another encoding, one split over several lines or calls, and text in a screenshot.
- **It can mask something harmless,** such as a made-up password in a test file. The agent sees `[masked secret]` there and has to look at the file another way.
- **It does not work in Codex:** Codex 0.180.0 has no way for a hook to change what a tool returned. A hook can only reject the result, which makes a command that finished look like one that failed.

If a real key did reach the chat, replace it with a new one. Masking lowers the odds; it doesn't make a printed secret safe.

## Wait loops that never end

An agent that waits for a job sometimes writes a loop that can't finish, and the chat hangs until someone notices. Set `"pkill_guard": { "block_wait_loops": true }` to refuse two of them:

- a loop that waits on a process by name when the loop's own command holds that name, so it finds itself: `while pgrep -f "npm test"; do sleep 5; done`;
- in Claude Code, `while true` or `until false` with a `sleep` and nothing that stops it, unless it runs in the background.

The refusal says what to do instead, such as waiting on the PID. Loops that wait for a file, a port or a URL, and loops with a counter, a time limit or a `break`, are left alone.

## Settings

Every guard reads `~/.config/agent-guards/settings.json` if it exists (or the file named by `AGENT_GUARDS_CONFIG`). `settings.example.json` lists every key with its default.

```json
{
  "enabled_guards": ["git_attribution_guard"],
  "disabled_guards": ["pkill_guard"],
  "rm_guard": { "protected_action": "ask", "max_mb": 500 },
  "big_read_guard": { "max_bytes": 262144, "retry_window_seconds": 120 }
}
```

The keys most people change:

- `rm_guard.protected_action`: `deny` (default) or `ask` for protected folders.
- `secret_output_guard.block_process_listings`: set `false` if you need `ps aux`. Listings that include environment variables, such as `ps auxe`, stay refused.
- `secret_output_guard.redactor_command`: the name of a filter you pipe output through (for example `redact-secrets.py`); a pipeline that ends in it is allowed.
- `on_error` (the six checks): `ask` or `none`, what to do when the check itself fails.
- `big_read_guard.retry_window_seconds`: `0` refuses every large unscoped read; `120` lets the same read through on a second try within two minutes.
- `product` and `help_suffix` (the six checks): a name to put before the message and a sentence to add after it, such as who to ask for help.

To switch everything off for one session, set `AGENT_GUARDS_OFF=1`; for one guard, `AGENT_GUARDS_RM_GUARD_OFF=1`, `AGENT_GUARDS_MASK_SECRETS_OFF=1` and so on. Two guards accept a one-command override that a person types: `ALLOW_SECRET_OUTPUT=1 <command>` and `PKILL_GUARD_OK=1 <command>`. The agent reads the refusal message and can type the override itself. Set `mention_override` to `false` to leave it out of the message, or `allow_inline_override` to `false` to ignore it altogether.

## Use one script on its own

Each script runs as `python3 <script> --harness claude|codex|agy` with the hook payload on stdin. To vendor a single file, copy it and register it as a `PreToolUse` hook with the matching `--harness`, or set `default_harness` inside its `SETTINGS` block. `mask_secrets.py` is a `PostToolUse` hook and takes `claude` or `agy`; set `default_enabled` to `True` in its `SETTINGS` block if you don't use the settings file. `scripts/run_all.py --harness agy` runs the five shell guards one after another and returns the first refusal.

## Uninstall

- Claude Code: `/plugin uninstall agent-guards@cross-model-agent-delegation`
- Codex: `codex plugin remove agent-guards@cross-model-agent-delegation`
- agy: `python3 guards/install/agy.py uninstall`

## Releases

agent-guards has its own version and tags (such as `guards-v1.1.0`), separate from the delegation plugins. Each release lists a SHA-256 for every script and hook file in `guards-SHA256SUMS`, so anyone vendoring the files can pin both the tag's commit and the hashes.

## Tests

```bash
python3 -m unittest discover -s guards/tests
```

`test_hook_contract.py` runs every registered hook command as its tool would, with the JSON that tool sends, and checks that the answer has the shape the tool accepts.
