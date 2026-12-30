/** One run, as `delegated-jobs.py list --json` reports it. */
export type Job = {
  id: string
  family: string
  status: 'running' | 'done' | 'failed'
  title: string
  label?: string
  cwd?: string
  progress?: string
  out?: string
}

declare module 'claude-code' {
  interface PluginState {
    'cross-model-delegation': { jobs: Shaped<Job[]>; stamp: string; error: string }
  }
}
