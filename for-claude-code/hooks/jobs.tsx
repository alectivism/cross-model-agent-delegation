// The /jobs pane: every delegated run that is going or ended in the last 2 hours, from delegated-jobs.py.
// It makes no model calls. It scans only while the pane is open and showing.
import { atom, read, update } from 'claude-code'
import type { EngineInterface, Register } from 'claude-code'

import type { Job } from './types'

const PANE = 'delegated-jobs'
const EVERY_MS = 4000
// Change the tag when Job's fields change: values an earlier version stored are then ignored.
const jobs = atom({ plugin: 'cross-model-delegation', key: 'jobs' } as const, [], { shape: 'jobs-1' })
const stamp = atom({ plugin: 'cross-model-delegation', key: 'stamp' } as const, '')
const error = atom({ plugin: 'cross-model-delegation', key: 'error' } as const, '')

const MARK = { running: '●', done: '✓', failed: '✗' } as const
const COLOR = { running: 'yellow', done: 'green', failed: 'red' } as const

const script = ($: EngineInterface) => `${$.plugin.root}/skills/cross-model-delegation/scripts/delegated-jobs.py`

async function scan($: EngineInterface): Promise<Job[]> {
  const result = await $.process.run(['python3', script($), 'list', '--json'], { timeoutMs: 15000 })
  if (result.exitCode !== 0) throw new Error(result.stderr.trim().split('\n').pop() || `exit ${result.exitCode}`)
  return JSON.parse(result.stdout) as Job[]
}

let timer: { cancel: () => void } | undefined
let isBusy = false

function stop() {
  timer?.cancel()
  timer = undefined
}

async function refresh($: EngineInterface) {
  if (isBusy) return
  isBusy = true
  try {
    const pane = (await $.ui.panes()).find(p => p.id === PANE)
    if (!pane) return stop()
    if (!pane.isShown) return // a tab behind another pane: wait until it shows
    const found = await scan($)
    await update($, jobs, () => found)
    await update($, error, () => '')
  } catch (err) {
    await update($, error, () => String((err as Error)?.message ?? err).slice(0, 200))
  } finally {
    isBusy = false
  }
  try {
    const now = new Date(await $.clock.now())
    await update($, stamp, () => now.toTimeString().slice(0, 8))
  } catch {
    stop() // the session that started this timer is gone
  }
}

async function open($: EngineInterface) {
  const opened = await $.ui.open({ id: PANE, title: 'Delegated runs' })
  if (!timer) timer = $.clock.every(EVERY_MS, () => void refresh($))
  await refresh($) // the first scan lands before /jobs answers, so the pane opens filled
  return opened
}

export const register: Register = on => {
  on('session.start', async ($, e, next) => {
    const started = await next(e)
    // Another plugin may own /jobs already. That must not stop the rest of this hook.
    await $.command
      .register({ name: 'jobs', description: 'Side pane of delegated Codex, Gemini, Grok and other-login runs (/jobs off closes it)' })
      .catch(() => undefined)
    // A reload while the pane is up keeps it fed. DELEGATED_JOBS_PANE=auto opens it in every session.
    if ((await $.ui.panes()).some(p => p.id === PANE) || (await $.env.get('DELEGATED_JOBS_PANE')) === 'auto') await open($)
    return started
  })

  on('command.run', { command: 'jobs' }, async ($, e) => {
    if (/^\s*(off|close|stop|hide)\s*$/i.test(e.args)) {
      stop()
      await $.ui.close({ id: PANE })
      return { text: 'Jobs pane closed. /jobs opens it again.' }
    }
    const opened = await open($)
    return {
      text: opened.isPlaced
        ? 'Jobs pane open. It refreshes every 4 seconds; /jobs off closes it.'
        : `The jobs pane is waiting for room: ${'reason' in opened ? String(opened.reason) : 'make the window wider'}`,
    }
  })

  on('ui.close', async ($, e, next) => {
    if (e.id === PANE) stop()
    return next(e)
  })

  on('ui.render', { component: 'Pane', requestId: PANE }, async ($, e) => {
    const { Box, Text, Button } = $.ui.resolve(e)
    const list = await read($, jobs)
    const when = await read($, stamp)
    const problem = await read($, error)
    const running = list.filter(j => j.status === 'running')
    const recent = list.filter(j => j.status !== 'running')
    // Fit the pane. The three newest finished runs keep their place under a long running list.
    let rows = (e.viewport?.rows ?? 40) - 3
    const height = (j: Job) => (j.status === 'running' ? 2 + (j.label ? 1 : 0) + (j.progress ? 1 : 0) : 3)
    const fits = (j: Job) => (rows -= height(j)) >= 0
    const newest = recent.slice(0, 3).filter(fits)
    const going = running.filter(fits)
    const older = recent.slice(newest.length).filter(fits)
    const hidden = list.length - newest.length - going.length - older.length

    return (
      <Box flexDirection="column">
        <Text dimColor wrap="truncate-end">
          {running.length} running · {recent.length} finished in 2h{when ? ` · ${when}` : ' · loading…'}
          {hidden > 0 ? ` · ${hidden} not shown` : ''}
        </Text>
        {problem && <Text color="red" wrap="truncate-end">scan failed: {problem}</Text>}
        {list.length === 0 && when && <Text dimColor>Nothing is running, and nothing finished lately.</Text>}
        {[...going, ...newest, ...older].map(job => (
          <Box flexDirection="column" marginTop={1}>
            <Text wrap="truncate-end">
              <Text color={COLOR[job.status]}>{MARK[job.status]} {job.status}</Text> {job.title}
            </Text>
            {job.label && <Text dimColor wrap="truncate-end">  {job.label}</Text>}
            {job.progress && <Text wrap="truncate-end">  {job.progress}</Text>}
            {job.status !== 'running' && job.out && (
              <Box flexDirection="row">
                <Text>  </Text>
                <Button key={`open-${job.id}`} onPress={() => void $.process.run(['python3', script($), 'open', job.id])}>open the answer</Button>
              </Box>
            )}
          </Box>
        ))}
      </Box>
    )
  })
}
