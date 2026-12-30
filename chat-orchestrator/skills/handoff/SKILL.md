---
name: handoff
description: Keep HANDOFF.md, a decision log on disk, so that work survives a compaction, a closed chat or a switch to another agent. Use for work that spans sessions, before long or risky operations, when the context fills up, when picking up a project that has a HANDOFF.md, or for "hand this off", "write this down", "where were we". Not for a task that ends in this session.
---

# Handoff

Record decisions and their reasons on disk **before** the work. The next session, or another agent, then continues from the file instead of from chat history that is gone.

## When to write

Write an entry **before** each of these:

- a decision that limits later work: an approach, a library, a schema, a file layout
- a destructive operation, or one that is hard to undo
- a long or expensive step
- the end of a session, planned or because the context is running out

Write one **right after** each of these:

- an approach failed
- you learned a fact that took real work to establish: how an API behaves, why the obvious way fails

## Where it lives

`HANDOFF.md` at the project root, one per project. In a shared repository, ask once whether to commit it (useful history) or list it in `.gitignore` (personal working state).

Template: [references/handoff-template.md](references/handoff-template.md).

## Workflow

1. **Look first.** If `HANDOFF.md` exists, read it before you start. Its decisions hold. To reopen one, say that you are doing so and why.
2. **Keep the run id** when you resume work. New work gets a new one.
3. **Append as you go.** Take the time from `date -u +%Y-%m-%dT%H:%MZ`. Never edit or remove an entry of the decision log, not even a wrong one. When something the log calls open or planned is done or dropped, append a line that says so.
4. **Rewrite the top block** at each update: status, current state, next steps, open questions. Rewrite the goal only when it changes. Everything below the divider only grows. In a log that several unrelated pieces of work share and that has no top block, don't add one, since it would show your task's status as the whole project's. Put status and next steps in your entry.
5. **Give the user the path** when you finish an update.

## Rules

- **Label the evidence.** Each entry says whether a result was observed (you ran it and saw the output) or reported (another agent or the user said so). Mix them up, and a wrong assumption can live on for sessions.
- **Self-contained.** A reader continues from `HANDOFF.md` alone. Give file paths, whole commands, and each acronym in full once.
- **Don't repeat the repository.** What the code, the Git log or the project instructions already say does not belong here. Record why a path was chosen and what failed.
- **Check before you hand over.** Compare each entry of this run with what really happened, and each evidence line with what it claims. Add forks and abandoned approaches that are missing. An entry that no longer holds gets a new entry that replaces it.
- **On pickup, state** what you inherited, what is pending and your first action. Don't redo finished work. Check inherited claims again when their inputs may have changed: a dependency, an outside system, a file somebody else edits.
- **Keep it readable.** Past about 60 entries, move the log to `HANDOFF-<run id>-archive.md` and start a new one with the goal, the top block, the decisions that still hold, and the archive's path.
- Never write passwords, keys or private messages into it.
