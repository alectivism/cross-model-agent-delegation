import { atom, read, update } from 'claude-code'
import type { EngineInterface, On, RenderInput, RenderNode } from 'claude-code'

import type { Run } from '../types'

const runs = atom({ plugin: 'prompt-extras', key: 'runs' } as const, [])
const SHOWN = 4

let isLooking = false
let failures = 0

/** Asks the process table which commands still run. The script also reads the latest step of an agent CLI. */
async function look($: EngineInterface): Promise<void> {
  const asked = await read($, runs)
  if (isLooking || !asked.length) return
  isLooking = true
  let found: Omit<Run, 'command' | 'title'>[]
  try {
    const { CLAUDE_PID = '' } = await $.process.hookEnv()
    const answer = await $.process.run(['python3', `${$.plugin.root}/scripts/background_runs.py`, CLAUDE_PID], {
      stdin: JSON.stringify(asked.map(({ id, command }) => ({ id, command }))),
      timeoutMs: 10000,
    })
    found = JSON.parse(answer.stdout)
    failures = 0
  } catch {
    // A busy machine may miss one look. After three, show nothing rather than a list that is out of date.
    if (++failures < 3) return
    if (failures === 3) $.ui.log("prompt-extras can't list background commands: it needs python3 (3.9 or newer) and ps.")
    found = []
  } finally {
    isLooking = false
  }
  await update($, runs, list =>
    list.flatMap(run => {
      const now = found.find(one => one.id === run.id)
      if (now) return [{ ...run, ...now }]
      return asked.some(one => one.id === run.id) ? [] : [run]
    }),
  )
}

async function track($: EngineInterface, id: string | undefined, command: string, title: string): Promise<void> {
  if (!id) return
  await update($, runs, list => [...list, { id, command, title, elapsed: '', agent: '', step: '' }])
  await look($)
}

export function backgroundRuns(on: On): void {
  on('session.start', async ($, e, next) => {
    const started = await next(e)
    if (e.isInteractive) $.clock.every(4000, () => look($))
    return started
  })

  on('tool.call', { tool: 'Bash' }, async ($, e, next) => {
    const ran = await next(e)
    if (ran.deny === undefined && !ran.isError) {
      void track($, ran.result.backgroundTaskId, e.command, e.description ?? e.command)
    }
    return ran
  })
}

/** The list above the prompt, or nothing when no command runs. */
export async function runsRow($: EngineInterface, e: RenderInput<'AbovePrompt'>): Promise<RenderNode | undefined> {
  const list = await read($, runs)
  if (!list.length) return undefined
  const { Box, Text } = $.ui.resolve(e)
  return (
    <Box flexDirection="column">
      {list.slice(0, SHOWN).map(run => (
        <Text key={run.id} wrap="truncate-end">
          <Text color="claude">● </Text>
          {run.title.replace(/\s+/g, ' ')}
          <Text dimColor>{[run.elapsed, run.agent, run.step].filter(Boolean).map(part => ` · ${part}`).join('')}</Text>
        </Text>
      ))}
      {list.length > SHOWN && <Text dimColor>{`  and ${list.length - SHOWN} more`}</Text>}
    </Box>
  )
}
