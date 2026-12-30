# prompt-extras

Three small additions to Claude Code in the terminal:

- **Last reply kept:** When a conversation is compacted, Claude Code replaces it with a summary. If Claude's last answer to you is lost in that, this plugin hands it back to Claude word for word, so "do the second one" still works.
- **Background commands in view:** Each command running in the background gets a line above the prompt, with how long it has run. For Codex and Antigravity (`agy`) the line also shows what the agent is doing.
- **Pasted pictures and text in view:** A pasted picture gets a thumbnail above the prompt; click it to enlarge it. A long paste that Claude Code folded into `[Pasted text #1 +15 lines]` gets a button that puts the text back so you can edit it.

It needs Claude Code 2.1.337 or newer, and works in Claude Code only.

## Install

```bash
claude plugin install prompt-extras --marketplace alectivism/cross-model-agent-delegation
```

Inside a session, the same install is `/plugin install prompt-extras --marketplace alectivism/cross-model-agent-delegation`. Start a new session afterwards.

## Example

With two commands running and one picture and one long text pasted, the lines above the prompt look like this (the picture itself is drawn after `#1`):

```
● Review the header change · 3m · Codex · reading header.tsx
● Run the test suite · 41s
 #1 ▇▇▇   [ edit paste #2 ]
──────────────────────────────────────────────
❯ Why does [Image #1] differ from [Pasted text #2 +15 lines]
```

## What each part does

**Last reply kept:** Claude Code often keeps the newest messages through a compaction by itself, and then this part does nothing. It steps in when the last reply is in neither the summary nor the kept messages, for example when an automatic compaction comes in the middle of the next turn. The reply goes to Claude as a reminder with the next request, at its full length. If the last turn only answered a background notice, the last reply to you comes along too. Replies of a turn that is still running, and the compaction of a subagent, are left out.

**Background commands in view:** The list covers commands that Claude's Bash tool runs in the background, up to four lines and a count of the rest. It looks at the process list every four seconds while something runs, and a line goes away when its command has ended. A Codex step is read from the session log that Codex keeps open. Antigravity shows a count of its steps, on macOS only. This part needs `python3` (3.9 or newer) and `ps`.

**Pasted pictures and text in view:**

- Click a thumbnail to enlarge it and click again to close it. The enlarged picture takes up to half the window. Without a mouse, press ctrl+x, then tab, to reach the row, and enter to open it.
- Pictures are drawn in terminals that support the kitty graphics protocol, such as Ghostty and kitty. Other terminals show the word "image" in the same place.
- Only PNG pictures get a thumbnail, because that is what these terminals can draw. A screenshot from the clipboard is a PNG; a JPEG dragged in is not, and is still sent to Claude as usual.
- The "edit paste" button works on macOS only. Claude Code doesn't give a plugin the folded text, so the plugin reads the clipboard at the moment you paste. If the clipboard holds something else by then, there is no button. Pasting the same text a second time also unfolds it; Claude Code does that itself.

## Options

All three parts are on by default. `/plugin configure prompt-extras@cross-model-agent-delegation` shows a switch for each:

| Option | Part |
|---|---|
| `keep_last_reply` | Last reply kept |
| `background_runs` | Background commands in view |
| `attachments` | Pasted pictures and text in view |

You can also set them in `~/.claude/settings.json`:

```json
{
  "pluginConfigs": {
    "prompt-extras@cross-model-agent-delegation": { "options": { "background_runs": false } }
  }
}
```

A change takes effect in the next session. If one part fails, the other two carry on.

## What it reads and stores

It writes no files and sends nothing anywhere. A reply it hands back becomes part of the conversation, so Claude Code saves it in the chat's own log like any other message. The list, the thumbnails and the text of a folded paste are kept in memory until the session ends.

It reads:

- the process list, and the logs that Codex and Antigravity keep of their own runs, while a background command runs;
- the pictures Claude Code saves for the session in its temporary folder;
- the clipboard, once, each time Claude Code folds something you paste (macOS).

## Turn it off or remove it

```
/plugin disable prompt-extras@cross-model-agent-delegation
/plugin uninstall prompt-extras@cross-model-agent-delegation
```

It leaves nothing behind.

## What was tested

On 2026-12-30, on macOS, from an installed copy: all three parts in Claude Code 2.1.337 and 2.1.358, with real Codex and Antigravity runs in the list. In cmux, which is built on Ghostty, a thumbnail and its enlarged picture took up the right number of rows and columns. Not tested: Linux, and other terminals that can draw pictures.

## Tests

```bash
python3 -m unittest discover -s prompt-extras/tests
```

This also runs `claude plugin validate` and `claude plugin test`, which work offline, when Claude Code is installed. `tests/extras.test.tsx` holds the tests of the interface parts.
