/** A background command still running. `agent` names the agent CLI inside it, if there is one. */
export type Run = { id: string; command: string; title: string; elapsed: string; agent: string; step: string }

/** A pasted picture the draft holds: its number in `[Image #N]`, Claude Code's own copy, and its size in pixels. */
export type Picture = { n: string; path: string; width: number; height: number }

/** The text behind a `[Pasted text #N]` tag. */
export type Paste = { n: string; text: string }

declare module 'claude-code' {
  interface PluginState {
    'prompt-extras': { runs: Run[]; pictures: Picture[]; pastes: Paste[]; enlarged: string; handed: { session: string; toPerson: string } }
  }
}
