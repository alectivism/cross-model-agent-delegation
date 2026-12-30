import type { On, ProcessRunResult, SessionMessage } from 'claude-code'
import { describe, expect, mock, test } from 'claude-code/testing'

const BAND = {
  plugin: 'prompt-extras',
  component: 'AbovePrompt',
  surface: 'terminal',
  props: {
    hasSurvey: false, isCollapsed: false, isWorking: false, maxRows: 20, bodyColumns: 100,
    scroll: { offset: 0, bodyRows: 19 }, view: { isScrolledBack: false },
  },
} as const
const REPLY = 'The acme-site header is fixed.\n\n- build 4417'
const user = (text: string): SessionMessage => ({ role: 'user', text, toolUses: [] })
const claude = (text: string): SessionMessage => ({ role: 'assistant', text, toolUses: [] })
const usesTool = (text: string): SessionMessage => ({
  role: 'assistant', text, toolUses: [{ tool_use_id: 'toolu_1', tool: 'Bash', input: { command: 'ls' } }],
})
const toolResult: SessionMessage = {
  role: 'user', text: '', toolUses: [], toolResults: [{ tool_use_id: 'toolu_1', text: 'ok', isError: false, result: 'ok' }],
}
const NOTICE = user('<task-notification>\n<task-id>b1</task-id>\n</task-notification>')

/** Stands in for the engine: a compaction that leaves `kept`, and the rows a hook adds to the conversation. */
function engine(on: On, kept: SessionMessage[], sent: string[]): void {
  on('session.id', () => ({ value: 'session-1' }))
  on('session.compact', () => ({ messages: [user('Summary: Maya asked about the header.'), ...kept] }))
  on('session.append', (_, e, next) => {
    sent.push(JSON.stringify(e.message.content))
    return next(e)
  })
}

describe('last reply', () => {
  const conversation = [user('Fix the header'), usesTool('Looking.'), toolResult, claude(REPLY)]

  test('comes back word for word when the compaction dropped it', async ($, on) => {
    const sent: string[] = []
    engine(on, [], sent)
    await $.session.compact({ trigger: 'manual', messages: conversation })
    expect(sent.length).toBe(1)
    expect(sent[0]).toContain(JSON.stringify(REPLY).slice(1, -1))
    expect(sent[0]).not.toContain('Looking.')
  })

  test('is left alone when the compaction kept it', async ($, on) => {
    const sent: string[] = []
    engine(on, [claude(REPLY)], sent)
    await $.session.compact({ trigger: 'auto', messages: conversation })
    expect(sent.length).toBe(0)
  })

  test('is the finished turn\'s, not the running one\'s', async ($, on) => {
    const sent: string[] = []
    engine(on, [], sent)
    const running = [user('Now the footer'), usesTool('Checking the footer.'), toolResult]
    await $.session.compact({ trigger: 'auto', messages: [...conversation, ...running] })
    expect(sent[0]).toContain('build 4417')
    expect(sent[0]).not.toContain('Checking the footer.')
  })

  test('comes with the reply to a background notice after it', async ($, on) => {
    const sent: string[] = []
    engine(on, [], sent)
    await $.session.compact({ trigger: 'manual', messages: [...conversation, NOTICE, claude('The tests passed.')] })
    expect(sent[0]).toContain('build 4417')
    expect(sent[0]).toContain('The tests passed.')
  })

  test('survives a second and a third compaction with no new reply to the person', async ($, on) => {
    const sent: string[] = []
    engine(on, [], sent)
    await $.session.compact({ trigger: 'auto', messages: conversation })
    await $.session.compact({ trigger: 'auto', messages: [user('Summary'), usesTool(''), toolResult] })
    await $.session.compact({ trigger: 'auto', messages: [user('Summary'), NOTICE, claude('The tests passed.')] })
    expect(sent.length).toBe(3)
    expect(sent[1]).toContain('build 4417')
    expect(sent[2]).toContain('build 4417')
    expect(sent[2]).toContain('The tests passed.')
  })

  test('stays out of a subagent\'s compaction and a prepared one', async ($, on) => {
    const sent: string[] = []
    engine(on, [], sent)
    await $.session.compact({ trigger: 'auto', messages: conversation, agentId: 'agent-1' })
    await $.session.compact({ trigger: 'precompute', messages: conversation })
    expect(sent.length).toBe(0)
  })

  test('is off when its option is off', { options: { keep_last_reply: false } }, async ($, on) => {
    const sent: string[] = []
    engine(on, [], sent)
    await $.session.compact({ trigger: 'manual', messages: conversation })
    expect(sent.length).toBe(0)
  })
})

const printed = (stdout: string, exitCode = 0) => ({ value: { exitCode, stdout, stderr: '' } as ProcessRunResult })

describe('background runs', () => {
  const start = { tool: 'Bash', command: 'npm test', description: 'Run the tests', run_in_background: true } as const

  /** Stands in for the engine: Bash gives a background id, and the script answers what `answer` says at that moment. */
  function runs(on: On, answer: () => string): void {
    on('session.start', (_, e) => ({ cwd: e.cwd }))
    on('tool.call', () => ({ result: { stdout: '', stderr: '', interrupted: false, backgroundTaskId: 'b1' } }) as never)
    on('process.hookEnv', () => ({ value: { CLAUDE_PID: '42' } }))
    on('process.run', () => printed(answer()))
    on('ui.log', () => ({ value: undefined }))
  }

  test('lists a command while it runs and drops it when it has ended', async ($, on) => {
    const clock = mock.clock(on)
    let answer = JSON.stringify([{ id: 'b1', elapsed: '12s', agent: 'Codex', step: 'running tests' }])
    runs(on, () => answer)
    await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true })
    await $.tool.call(start)
    await clock.settle()
    const ui = await $.ui.mount(BAND)
    expect((await ui.find({ type: 'Text', text: /Run the tests/ }))?.text).toBe('● Run the tests · 12s · Codex · running tests')
    expect(await ui.keepsBeneath()).toBe(true)
    answer = '[]'
    await clock.advance(4000)
    expect(await ui.find({ type: 'Text', text: /Run the tests/ })).toBe(undefined)
    await ui.unmount()
  })

  test('forgives two failed looks, then empties the list', async ($, on) => {
    const clock = mock.clock(on)
    runs(on, () => '')
    await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true })
    await $.tool.call(start)
    await clock.advance(4000)
    const ui = await $.ui.mount(BAND)
    expect((await ui.find({ type: 'Text', text: /Run the tests/ }))?.text).toBe('● Run the tests')
    await clock.advance(4000)
    expect(await ui.find({ type: 'Text', text: /Run the tests/ })).toBe(undefined)
    await ui.unmount()
  })

  test('stays when the attachments row fails', async ($, on) => {
    const clock = mock.clock(on)
    runs(on, () => JSON.stringify([{ id: 'b1', elapsed: '12s', agent: '', step: '' }]))
    on('state.get', (_, e, next) => {
      if (JSON.stringify(e).includes('pictures')) throw new Error('broken on purpose')
      return next(e)
    })
    await $.tool.call(start)
    await clock.settle()
    const ui = await $.ui.mount(BAND)
    expect((await ui.find({ type: 'Text', text: /Run the tests/ }))?.text).toBe('● Run the tests · 12s')
    await ui.unmount()
  })

  test('is off when its option is off', { options: { background_runs: false } }, async ($, on) => {
    const clock = mock.clock(on)
    let looks = 0
    runs(on, () => { looks++; return '[]' })
    await $.tool.call(start)
    await clock.settle()
    expect(looks).toBe(0)
  })
})

/** Raises the event of a change to the draft, which the types leave off `$` as no plugin may raise it. */
function draftChanged($: unknown, text: string, kind = 'engine'): Promise<unknown> {
  const { prompt } = $ as { prompt: { change: (input: unknown) => Promise<unknown> } }
  return prompt.change({ text, cursor: text.length, origin: { kind } })
}

describe('attachments', () => {
  const PNG = btoa(String.fromCharCode(0, 0, 0, 240, 0, 0, 0, 160))
  const PASTED = 'one\ntwo\nthree'

  /** Stands in for the engine: the session's folders, one saved picture and the clipboard. */
  function box(on: On, clipboard: string, fills: string[] = [], draft = '') {
    mock.env(on, {})
    on('session.info', () => ({ value: { platform: 'macos', transcriptPath: '/config/projects/-acme-site/s1.jsonl' } }) as never)
    on('process.run', (_, e) => printed(e.argv[0] === 'id' ? '501\n' : clipboard))
    on('fs.list', (_, e) => {
      if (e.path !== '/tmp/claude-501/-acme-site/s1/images') throw new Error('no such folder')
      return { value: [{ name: '1.png', kind: 'file', size: 900, mtimeMs: 1, isLink: false }, { name: '2.jpg', kind: 'file', size: 900, mtimeMs: 1, isLink: false }] }
    })
    on('fs.read', () => ({ value: { base64: PNG } as never }))
    on('prompt.change', (_, e) => ({ text: e.text }))
    on('prompt.read', () => ({ value: { text: draft, cursor: 0 } }))
    on('prompt.fill', (_, e) => {
      fills.push(e.text)
      return { isFilled: true } as never
    })
    return mock.clock(on)
  }

  test('shows a pasted picture in its own shape, and a click enlarges it', async ($, on) => {
    const clock = box(on, '')
    await draftChanged($, 'look [Image #1] and [Image #2]')
    await clock.settle()
    const ui = await $.ui.mount(BAND)
    const small = await ui.find({ type: 'Image' })
    expect(small?.props).toMatchObject({ columns: 6, rows: 2 })
    await ui.press({ key: 'picture-1' })
    expect((await ui.findAll({ type: 'Image' })).map(one => one.props)).toMatchObject([{ columns: 36, rows: 12 }, { columns: 6, rows: 2 }])
    await ui.press({ key: 'enlarged' })
    expect((await ui.findAll({ type: 'Image' })).length).toBe(1)
    await draftChanged($, '')
    await clock.settle()
    expect((await ui.findAll({ type: 'Image' })).length).toBe(0)
    await ui.unmount()
  })

  test('puts a folded paste back as text', async ($, on) => {
    const fills: string[] = []
    const clock = box(on, PASTED, fills, 'see [Pasted text #1 +2 lines] ok')
    await draftChanged($, 'see [Pasted text #1 +2 lines] ok')
    await clock.settle()
    const ui = await $.ui.mount(BAND)
    await ui.press({ key: 'paste-1' })
    expect(fills).toEqual([`see ${PASTED} ok`])
    await ui.unmount()
  })

  test('offers no button when the clipboard holds something else, or the prompt was recalled', async ($, on) => {
    const clock = box(on, 'a different text')
    await draftChanged($, '[Pasted text #1 +2 lines]')
    await clock.settle()
    await draftChanged($, '[Pasted text #2 +0 lines]', 'history')
    await clock.settle()
    const ui = await $.ui.mount(BAND)
    expect(await ui.find({ type: 'Button' })).toBe(undefined)
    await ui.unmount()
  })

  test('is off when its option is off', { options: { attachments: false } }, async ($, on) => {
    const clock = box(on, '')
    await draftChanged($, '[Image #1]')
    await clock.settle()
    const ui = await $.ui.mount(BAND)
    expect(await ui.find({ type: 'Image' })).toBe(undefined)
    await ui.unmount()
  })
})
