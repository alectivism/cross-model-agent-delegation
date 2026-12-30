---
name: cross-model-delegation
description: Hand a task to another model family and read back the answer. Codex CLI (GPT, "ask Codex") for code, code review and reasoning; Gemini through the Antigravity CLI (agy, "ask Gemini") for plans, prose, a third opinion, hard reasoning and images; Grok ("ask Grok") for a fourth opinion and live web and X research. Use for cross-model review, second opinions, votes from several families, follow-up conversations with another model, watching delegated runs (/jobs), or seeing how much of each plan is left. Not for messaging a chat in another tab (use agent-chats).
---

# Hand work to Codex, Gemini and Grok

Three wrappers, one pattern: pick a class, run the script, read the file it names. The class decides the model, effort and permissions, so never put `codex exec`, `agy -p` or `grok -p` flags together by hand.

```bash
${CLAUDE_SKILL_DIR}/scripts/codex-run.sh <class> [options] "<full brief>"
${CLAUDE_SKILL_DIR}/scripts/agy-run.sh [options] <class> "<full brief>"
${CLAUDE_SKILL_DIR}/scripts/grok-run.sh [options] <class> "<full brief>"
# the last line printed is OUT=<file>: read that file
```

Other agents: read `${CLAUDE_SKILL_DIR}` as this skill's folder. First time, or when something fails: `scripts/doctor.sh` says which CLIs are installed and signed in, and what to do about the rest.

## Where the work goes

| Work | Send it to |
|---|---|
| Code changes, code review, reasoning | `codex-run.sh` |
| Second opinion on a plan, spec, research or prose; another draft; images | `agy-run.sh` |
| One more vote; what is happening now on the web and X | `grok-run.sh` |
| Claude work on your second login | `alt-run.sh` in the `claude-accounts` skill |
| Anything that needs this conversation, your MCP servers or your voice | keep it here |

## Rules for every run

- **Write a full brief.** The other model sees none of this conversation, and no MCP servers or skills. Give it the goal, the files, what you already ruled out, and the shape of the answer you want.
- **Read OUT and check the exit status.** 0 worked. 1 failed, and OUT says why. 2 is bad usage or a program that isn't installed. 3, Codex only, means nothing was sent. Never pipe a wrapper through `head` or `tail`: that can drop part of the answer.
- **Follow up in the same conversation.** Start with `--session`, keep the printed `SESSION=<id>`, then pass `--resume <id>` with only the new message. Repeat the class, `-C`, `--model` and `--escalate`. One turn at a time.
- **Run long jobs where you can see them:** a runner agent, below, or a background command that reports when it ends. A review with a folder to read can take 10 to 20 minutes.
- **`--escalate` is one rung up.** Use it after a run failed, or up front when a wrong answer would cause something you can't undo. Say which.
- **If no class fits, say so.** Don't invent flags.

## An answer is a claim, not evidence

- "Tests pass" and "no other callers" are claims. Run the check yourself. If you can't, call it reported, not observed.
- Read the changed lines, not the summary of them.
- A clean verdict can mean the model never looked. Check that the answer names the files it read.
- Verify before you commit, push, send, publish or delete anything on the strength of it.

"Codex reported X; I ran `pytest` and saw 8 passed" is how to report it.

## Codex

| Class | Model / effort | May edit | Use for |
|---|---|---|---|
| `commit` | fast / low | no | commit messages, renames, trivial mechanical work |
| `implement` | standard / medium | yes | a bounded, specified code change |
| `explore` | standard / medium | no | a question that needs reading around a repo |
| `ingest` | standard / medium | no | long, read-heavy extraction |
| `prose` | standard / medium | no | plain-language critique of text |
| `review` | strongest / medium | no | reviews, second opinions, verdicts, architecture |
| `hardest` | strongest / high | no | another class failed, or the problem is truly hard |

- **Models resolve by themselves.** Strongest is the newest Astra, standard the newest Sol, fast the newest Luna in Codex's own model list. On 2026-12-30 that was `gpt-6.3-astra`, `gpt-6.2-sol` and `gpt-6-luna`. Astra uses 4 times Sol's credits per token, so only `review` and `hardest` run on it.
- **A run starts with nothing connected:** no MCP servers, plugins, ChatGPT apps, computer or browser use, or web search. `--web` turns search on. `--apps gmail,slack` turns on the read-only tools of those connectors.
- **Folders:** read-only classes work in any folder. `implement` and `--write` need a git repository, because git is how you undo the edits.
- **Other options:** `--effort`, `--model`, `--schema <file>` for strict JSON, `--img <file>`, `--verbosity`. All of them, the evidence on effort, sub-agents and `ultra`: [references/codex.md](references/codex.md).
- **"Fast" means two things.** The fast *model* is Luna, small and cheap. The Fast *service tier* (`--priority`) is the same model answering sooner for 2 to 2.5 times the usage. It is off unless you ask for it. `CODEX_PRIORITY=1` turns it on for every call, and `--standard` turns it off for one.
- **Images:** Codex has a built-in image tool that uses your ChatGPT plan: `codex-run.sh implement -C <git folder> "Use your built-in image_gen tool to generate <picture>, then copy it here as <name>.png"`.

## Gemini

| Class | Model | `--escalate` | Use for |
|---|---|---|---|
| `review` | Neon, medium | Neon, high | second opinion on a draft, plan, argument or code |
| `prose` | Neon, medium | Neon, high | another draft, tone critique |
| `task` with `-C` | Orchestrator: Neon plans | Carbon plans | several steps over a folder |
| `fast` | Helium, low | Helium, medium | extraction, mechanical work, big files |
| `image` | Neon, medium | Neon, high | pictures; the renderer is the same either way |
| `hardest` | Carbon, high | none | see the review rules below |

- **Neon first.** Carbon is Google's strongest model and uses several times more of the quota all Gemini classes share. Only `hardest` runs on it, and `task --escalate` plans with it.
- **Without `-C` a run can only read and search the web. With `-C` it can run commands and edit files in that folder,** so pass a copy when it must not change anything. It can't write outside the folder.
- Your own agy rules, skills and MCP servers don't load.

Which model when, permissions, quota, images: [references/gemini-agy.md](references/gemini-agy.md).

## Grok

| Class | Effort | Use for |
|---|---|---|
| `review` | medium | one more opinion or vote on a draft, plan, argument or code |
| `prose` | medium | critique of text |
| `research` | medium | live web and X search |
| `task` | medium | several steps of reading over a `-C` folder |
| `fast` | low | extraction, classification |

- It uses the newest plain Grok model your login lists (`grok-4.7` on 2026-12-30).
- **Every run is read-only,** so `-C` can point at the real folder. Grok can still read any file you can.
- **Search is not on every setup.** When Grok has no search tool, `research` exits 1 and says so. Then use your own web search. Don't take its answer from memory.

Setup, limits and what was tested: [references/grok.md](references/grok.md).

## Watch the runs: runner agents and /jobs

A runner is a small Haiku subagent that starts one wrapper, waits, and returns the answer word for word. You can open it while it works, and the run goes on if the session ends.

Write the brief to a file. Then call the Agent tool with `codex-runner`, `agy-runner`, `grok-runner` or `claude-runner` (your second Claude login), a description such as `Codex review · signup form`, and:

```
Wrapper: codex-run.sh
Args: review -C /path/to/repo
Prompt file: /path/to/brief.md
```

- `/jobs` opens a side pane with every delegated run, also ones started by hand: model, time, latest step, and a button that opens the answer. `/jobs off` closes it. It needs Claude Code 2.1.287 or newer and makes no model calls.
- Without the agents: `scripts/delegated-jobs.py start --prompt-file <file> <wrapper> <args>`, then `wait <id>`. `list` prints the runs, and `watch` keeps the list on screen.

## How much of each plan is left

`scripts/quota.py line` prints one line without a model call:

`QUOTA claude 5h 42%/2h10m 7d 30%/4d2h H=0.96 OPEN | codex 7d 81%/3d4h H=0.42 TIGHT | prefer=claude`

- Percentages are used, then the time to the reset. `H` under 1 means it runs out before the reset. `TIGHT` is on pace to run out, `CLOSED` is nearly gone.
- `prefer=` is where work that could go anywhere should go. What the work needs comes first: never send it to a weaker model, or skip it, to save quota.
- To see it on every turn, add `quota.py line` as a `UserPromptSubmit` hook. With `CODEX_QUOTA_GATE=1`, `codex-run.sh` sends nothing when Codex is TIGHT or CLOSED. `CODEX_ALLOW_TIGHT=1` overrides that for one call.

## Reviews

- **One pass, one model.** Codex reviews code, Neon reviews plans and prose. Fix what you agree with, then let tests check the fixes.
- **Never review the same code twice.** A follow-up reads only the new diff.
- **Check a diff against its spec.** Give the reviewer the request and ask it to quote the line behind each finding: what is missing, what nobody asked for, what looks done and is wrong.
- **Ask it to refute.** "Find what is wrong with this" gets more than "What do you think?".
- **For a decision that matters,** run your own Claude subagent and one other family on the same brief at the same time. Where they disagree is the finding.
- **Use the most expensive model only** when two reviewers disagree on a point that blocks the work, or for one last red team before something you can't undo.

## Plans

1. Write your own notes first.
2. Have another family draft the plan from the same sources: `agy-run.sh -C <copy of the folder> task`.
3. Merge the two.
4. Red-team the result once: `agy-run.sh --escalate review`.
5. Check its claims against the files before you build.

## Effort

| Work | Effort |
|---|---|
| Mechanical, one right answer | low |
| Well specified: most changes, tests, docs, reading | medium |
| Unclear bugs, changes across layers, security and access, code nobody will review | high |
| `xhigh`, `max`, `ultra` | only after `high` fell short, and say why |

This holds for your own subagents too. The Agent tool takes `model` and, since Claude Code 2.1.292, `effort`. Pass both: a built-in agent started without a model usually runs on your session's.
