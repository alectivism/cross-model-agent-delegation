import { atom, read, update } from 'claude-code'
import type { On, SessionMessage } from 'claude-code'

const NOTICE = '<task-notification>'
// The last reply to the person, as of the last compaction. At the next one it may be in no message any more.
const handed = atom({ plugin: 'prompt-extras', key: 'handed' } as const, { session: '', toPerson: '' })

/**
 * The final reply of the last finished turn: its text after the last tool call. A turn that is still running has none yet,
 * so the turn before it counts. When the last turn only answered a background notice, that is `toNotice`, and `toPerson` is the
 * last reply before it.
 */
function lastReplies(messages: readonly SessionMessage[]): { toPerson: string; toNotice: string } {
  let toPerson = ''
  let toNotice = ''
  let isNotice = false
  let parts: string[] = []
  const finish = () => {
    if (!parts.length) return
    if (isNotice) toNotice = parts.join('\n\n')
    else [toPerson, toNotice] = [parts.join('\n\n'), '']
    parts = []
  }
  for (const message of messages) {
    if (message.role === 'assistant') {
      if (message.toolUses.length) parts = []
      else if (message.text.trim()) parts.push(message.text)
    } else if (!message.toolResults?.length && message.text.trim()) {
      finish()
      isNotice = message.text.trimStart().startsWith(NOTICE)
    }
  }
  finish()
  return { toPerson, toNotice }
}

/** Claude Code keeps the newest messages through a compaction, but not always the last reply. This puts it back when it is gone. */
export function lastReply(on: On): void {
  on('session.compact', async ($, e, next) => {
    const done = await next(e)
    // `precompute` prepares a later compaction: the conversation still holds the reply.
    if (e.agentId || e.trigger === 'precompute' || !done.messages) return done
    const kept = done.messages.map(message => message.text).join('\n')
    const session = await $.session.id()
    const found = lastReplies(e.messages)
    const before = await read($, handed)
    const toPerson = found.toPerson || (before.session === session ? before.toPerson : '')
    const lost = [toPerson, found.toNotice].filter(reply => reply && !kept.includes(reply.trim()))
    await update($, handed, () => ({ session, toPerson }))
    if (!lost.length) return done
    const text =
      'Your last reply before this conversation was compacted, word for word. The person has read it: treat it as what you ' +
      'last told them. The summary was written without it, so where the summary lists something as pending that this reply ' +
      `says is done, the reply is right.\n<last_reply>\n${lost.join('\n\n---\n\n')}\n</last_reply>`
    // A reminder to the model, not a prompt: it goes out with the next request and is not drawn as something the person typed.
    await $.session.append({ message: { type: 'user', content: [{ type: 'text', text }] } })
    return done
  })
}
