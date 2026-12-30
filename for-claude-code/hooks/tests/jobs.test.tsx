import type { On } from 'claude-code'
import { expect, mock, test } from 'claude-code/testing'

const JOBS = [
  { id: 'pid-4242', family: 'grok', status: 'running', title: 'Grok · review · 12m elapsed', label: 'Review the signup form', progress: 'started by hand', out: '/tmp/grok.md' },
  { id: '20270101-101500-codex-77', family: 'codex', status: 'done', title: 'Codex · commit · gpt-9-sol low · 22s', label: 'Write a commit message', out: '/tmp/jobs/77/out.md' },
  { id: '20270101-101400-agy-76', family: 'agy', status: 'failed', title: 'Gemini · fast · 3s' },
]
const RUN = { origin: { kind: 'composer' }, presentation: { isFullscreen: false, columns: 120 } } as const
const OK = { isStdoutTruncated: false, isStderrTruncated: false }
const PANE = {
  plugin: 'cross-model-delegation', component: 'Pane', requestId: 'delegated-jobs',
  props: { title: 'Delegated runs', isFocused: false, bodyColumns: 80, placement: 'dock', scroll: { offset: 0, bodyRows: 40 }, view: {} },
} as const

/** Stands in for the engine: panes that open and close, and a script that answers `answer`. */
function engine(on: On, answer: { exitCode: number; stdout: string; stderr: string }) {
  const opened: string[] = []
  const ran: string[][] = []
  mock.env(on, {})
  mock.clock(on, { now: Date.UTC(2027, 0, 1, 18, 30, 0) })
  on('command.register', () => ({ value: { command: 'jobs' } }))
  on('ui.open', (_, e) => {
    opened.push(e.id)
    return { value: { isPlaced: true } }
  })
  on('ui.close', (_, e) => {
    opened.splice(opened.indexOf(e.id), 1)
    return { value: undefined }
  })
  on('ui.panes', () => ({ value: opened.map(id => ({ id, title: 'Delegated runs', isShown: true, isFocused: false, isPlaced: true })) }))
  on('process.run', (_, e) => {
    ran.push([...e.argv])
    return { value: { ...answer, ...OK } }
  })
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  return { opened, ran }
}

test('/jobs opens the pane, lists every kind of run, and closes again', async ($, on) => {
  const { opened, ran } = engine(on, { exitCode: 0, stdout: JSON.stringify(JOBS), stderr: '' })
  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true })
  expect(opened).toEqual([]) // it never opens by itself
  expect((await $.command.run({ command: 'jobs', args: '', ...RUN })).text).toMatch(/pane open/)
  expect(opened).toEqual(['delegated-jobs'])
  // The script beside this plugin, wherever the plugin was installed.
  expect(ran[0]?.[1]).toMatch(/^\/.*\/skills\/cross-model-delegation\/scripts\/delegated-jobs\.py$/)
  expect(ran[0]?.slice(2)).toEqual(['list', '--json'])

  for (const surface of ['terminal', 'desktop'] as const) {
    const ui = await $.ui.mount({ ...PANE, surface })
    expect(await ui.find({ type: 'Text', text: /1 running · 2 finished in 2h/ })).toBeTruthy()
    expect(await ui.find({ type: 'Text', text: /Grok · review · 12m elapsed/ })).toBeTruthy()
    expect(await ui.find({ type: 'Text', text: /started by hand/ })).toBeTruthy()
    expect(await ui.find({ type: 'Text', text: /✗ failed/ })).toBeTruthy()
    expect((await ui.findAll({ type: 'Button' })).length).toBe(1) // one finished run has an answer
    await ui.press({ key: 'open-20270101-101500-codex-77' })
    expect(ran.at(-1)?.slice(2)).toEqual(['open', '20270101-101500-codex-77'])
    await ui.unmount()
  }

  expect((await $.command.run({ command: 'jobs', args: 'off', ...RUN })).text).toMatch(/closed/)
  expect(opened).toEqual([])
})

test('a failing scan shows its last line in the pane', async ($, on) => {
  engine(on, { exitCode: 1, stdout: '', stderr: 'Traceback\nKeyError: pid' })
  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true })
  await $.command.run({ command: 'jobs', args: '', ...RUN })
  const ui = await $.ui.mount({ ...PANE, surface: 'terminal' })
  expect((await ui.find({ type: 'Text', text: /scan failed/ }))?.text).toMatch(/KeyError: pid/)
  await ui.unmount()
})
