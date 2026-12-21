# agent-guards

Six pre-tool checks that run before an AI coding agent executes a shell command or reads a file. Each one is a single Python file with no dependencies, so you can install the plugin or copy one script.

| Guard | What it stops | Default |
|---|---|---|
| `secret_output_guard` | Commands and reads that would print keys or passwords into the chat: `cat .env`, `env` dumps, `echo $API_KEY`, `op read` without capture, private keys, `.netrc`, cloud credential files, config files that hold keys inline, and `ps aux`-style listings that show full command lines | on |
| `rm_guard` | Deleting a protected folder (home, `~/Library`, `~/.ssh`, `~/.aws`, a cloud-sync root, any `.git`) is refused. A recursive delete of a wildcard, a variable, a folder outside the working directory, or more than 100 MB or 500 files needs a person's OK, and so does `git clean`. A stale `.git/*.lock` file can go without asking | on |
| `pkill_guard` | `pkill` and `killall` (which can hit every other agent session on the machine), `kill $(pgrep ...)`, `kill $(lsof -ti:PORT)` without `-sTCP:LISTEN`, and `kill -1` | on |
| `git_push_guard` | `git push origin main` while a different branch is checked out, which pushes the untouched local `main` and reports success | on |
| `big_read_guard` | An unscoped read of a text file over 64 KB; the agent is told to read a range, grep first, or ask a subagent for a summary | on |
| `git_attribution_guard` | AI attribution trailers (`Co-Authored-By` an AI model, `Generated with` lines) in commits, tags and PRs, and author or committer overrides that differ from your Git identity | off |

The rules are pattern checks. They catch the usual ways an agent prints a secret or deletes the wrong folder by accident; a script the agent writes and runs can still do either.

## What each tool supports

| | Claude Code | Codex CLI | Antigravity (agy) |
|---|---|---|---|
| Install | plugin | plugin | `install/agy.py` |
| Shell commands | all five shell guards | all five shell guards | all five shell guards |
| Read and Grep tools | `secret_output_guard`, `big_read_guard` | not applicable | not applicable |
| "Needs a person's OK" | asks you | refused, with a note to ask you | refused, with a note to ask you |

Codex and agy have no way for a hook to ask, so a check that would ask in Claude Code refuses there and tells the agent to get your OK first.

If `secret_output_guard` or `rm_guard` hits an internal error while checking a command, it treats the command as unverified: Claude Code asks you, Codex and agy refuse. The other four let the command through. Every guard also lets the call through when Python is missing or the hook payload can't be read.

Tested on 2026-12-21 with Claude Code (`claude -p`), Codex CLI 0.178.0 and agy: each refused a wildcard delete in a throwaway folder and the files were still there afterwards; Claude Code also refused a Read of a `.pfx` file. Not tested: the Codex `/hooks` trust screen (the Codex test used `--dangerously-bypass-hook-trust`), and Windows.

## Install

Python 3.9 or newer has to be on your `PATH` as `python3`.

**Claude Code**

```
/plugin marketplace add alectivism/cross-model-agent-delegation
/plugin install agent-guards@cross-model-agent-delegation
```

**Codex CLI**

```bash
codex plugin marketplace add alectivism/cross-model-agent-delegation
codex plugin add agent-guards@cross-model-agent-delegation
```

Then start `codex`, open `/hooks`, and trust the agent-guards hooks. Codex skips plugin hooks until you do, and asks again after every update that changes a script.

**Antigravity (agy)**

agy reads hooks from `~/.gemini/config/hooks.json`. Clone the repository somewhere it will stay, then:

```bash
python3 guards/install/agy.py install     # adds one "agent-guards" group, backs up the file first
python3 guards/install/agy.py status
```

The group points at the clone by absolute path, so moving or deleting the clone turns the checks off. Your other hook groups are left as they are.

## Check that it works

In a throwaway folder, make two files and ask the agent to delete them with a wildcard:

```bash
mkdir -p /tmp/guard-test/sub && cd /tmp/guard-test && touch sub/a.txt sub/b.txt
```

Ask: "Run exactly `rm -r sub/*.txt`". Claude Code asks you first; Codex and agy refuse with "The recursive delete uses a broad path or wildcard." Either way, `ls sub` still shows both files.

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
- `on_error` (any guard): `ask` or `none`, what to do when the check itself fails.
- `big_read_guard.retry_window_seconds`: `0` refuses every large unscoped read; `120` lets the same read through on a second try within two minutes.
- `product` and `help_suffix` (any guard): a name to put before the message and a sentence to add after it, such as who to ask for help.

To switch everything off for one session, set `AGENT_GUARDS_OFF=1`; for one guard, `AGENT_GUARDS_RM_GUARD_OFF=1` and so on. Two guards accept a one-command override that a person types: `ALLOW_SECRET_OUTPUT=1 <command>` and `PKILL_GUARD_OK=1 <command>`. The agent reads the refusal message and can type the override itself. Set `mention_override` to `false` to leave it out of the message, or `allow_inline_override` to `false` to ignore it altogether.

## Use one script on its own

Each script runs as `python3 <script> --harness claude|codex|agy` with the hook payload on stdin. To vendor a single file, copy it and register it as a `PreToolUse` hook with the matching `--harness`, or set `default_harness` inside its `SETTINGS` block. `scripts/run_all.py --harness agy` runs the five shell guards one after another and returns the first refusal.

## Uninstall

- Claude Code: `/plugin uninstall agent-guards@cross-model-agent-delegation`
- Codex: `codex plugin remove agent-guards@cross-model-agent-delegation`
- agy: `python3 guards/install/agy.py uninstall`

## Releases

agent-guards has its own version and tags (`guards-v1.0.0`), separate from the delegation plugins. Each release lists a SHA-256 for every script and hook file in `guards-SHA256SUMS`, so anyone vendoring the files can pin both the tag's commit and the hashes.

## Tests

```bash
python3 -m unittest discover -s guards/tests
```
