import type { Register } from 'claude-code'

import { attachments, attachmentsRow } from './attachments'
import { backgroundRuns, runsRow } from './background-runs'
import { lastReply } from './last-reply'

export const register: Register = (on, options) => {
  if (options.keep_last_reply !== false) lastReply(on)
  if (options.background_runs !== false) backgroundRuns(on)
  if (options.attachments !== false) attachments(on)

  // One hook draws both rows, and a row that fails is left out: two hooks on one event would fail together.
  on('ui.render', { component: 'AbovePrompt' }, async ($, e, next) => {
    const below = await next(e)
    if (e.props.hasSurvey) return below
    const runs = await runsRow($, e).catch(() => undefined)
    const attached = await attachmentsRow($, e).catch(() => undefined)
    if (!runs && !attached) return below
    const { Box } = $.ui.resolve(e)
    return <Box flexDirection="column">{below}{runs}{attached}</Box>
  })
}
