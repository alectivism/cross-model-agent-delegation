import { atom, read, update } from 'claude-code'
import type { EngineInterface, On, RenderInput, RenderNode } from 'claude-code'

import type { Paste, Picture } from '../types'

const pictures = atom({ plugin: 'prompt-extras', key: 'pictures' } as const, [])
const pastes = atom({ plugin: 'prompt-extras', key: 'pastes' } as const, [])
const enlarged = atom({ plugin: 'prompt-extras', key: 'enlarged' } as const, '')

const PICTURE = /\[Image #(\d+)\]/g
const PASTE = /\[Pasted text #(\d+)(?: \+(\d+) lines?)?\]/g

let seen = ''
let latest = 0

/** Where Claude Code saves this session's pasted and dragged pictures: <temp>/claude-<user id>/<project>/<session>/images. */
async function pictureFolder($: EngineInterface): Promise<string | undefined> {
  const { platform, transcriptPath } = await $.session.info()
  const [, project, session] = /([^/]+)\/([^/]+)\.jsonl$/.exec(transcriptPath) ?? []
  if (!project || !session) return undefined
  const system = platform === 'macos' ? '/tmp' : (await $.env.get('TMPDIR')) || '/tmp'
  const temp = (await $.env.get('CLAUDE_CODE_TMPDIR')) || system
  const { stdout } = await $.process.run(['id', '-u'])
  return `${temp.replace(/\/$/, '')}/claude-${stdout.trim()}/${project}/${session}/images`
}

/** The saved copy of picture N, which appears just after its tag. A terminal draws PNG alone, so a JPEG gets no thumbnail. */
async function findPicture($: EngineInterface, n: string): Promise<Picture | undefined> {
  const folder = await pictureFolder($)
  if (!folder) return undefined
  for (let tries = 0; tries < 15; tries++) {
    const files = await $.fs.list(folder).catch(() => [])
    const file = files.find(one => one.name.startsWith(`${n}.`) && one.size > 24)
    if (file) {
      if (!file.name.endsWith('.png')) return undefined
      const path = `${folder}/${file.name}`
      const { base64 } = await $.fs.read(path, { as: 'bytes', offset: 16, length: 8 })
      const size = new DataView(Uint8Array.from(atob(base64), c => c.charCodeAt(0)).buffer)
      return { n, path, width: size.getUint32(0) || 1, height: size.getUint32(4) || 1 }
    }
    await $.clock.sleep(200)
  }
  return undefined
}

/** Claude Code folds a long paste into a tag before a mod sees it, so its text is read back from the clipboard. macOS only. */
async function findPaste($: EngineInterface, lines: number): Promise<string | undefined> {
  if ((await $.session.info()).platform !== 'macos') return undefined
  const { stdout } = await $.process.run(['pbpaste'], { env: { LC_ALL: 'en_US.UTF-8' }, timeoutMs: 5000 })
  // Something else was copied since, or another app typed this: no button is better than the wrong text.
  const isSame = lines ? Math.abs(stdout.split('\n').length - 1 - lines) <= 1 : stdout.length > 0
  return isSame ? stdout.replace(/\r\n?/g, '\n') : undefined
}

/** Follows the draft: which pictures and folded pastes it holds now. */
async function follow($: EngineInterface, text: string, isPaste: boolean): Promise<void> {
  const tags = [...text.matchAll(PICTURE), ...text.matchAll(PASTE)].map(tag => tag[0]).join('')
  if (tags === seen) return
  seen = tags
  const turn = ++latest
  const before = { pictures: await read($, pictures), pastes: await read($, pastes) }
  const foundPictures: Picture[] = []
  for (const n of new Set([...text.matchAll(PICTURE)].map(tag => tag[1] ?? ''))) {
    const picture = before.pictures.find(one => one.n === n) ?? (await findPicture($, n))
    if (picture) foundPictures.push(picture)
  }
  const foundPastes: Paste[] = []
  for (const [, n = '', lines = '0'] of text.matchAll(PASTE)) {
    const known = before.pastes.find(one => one.n === n)?.text
    const body = known ?? (isPaste ? await findPaste($, Number(lines)) : undefined)
    if (body) foundPastes.push({ n, text: body })
  }
  if (turn !== latest) return
  await update($, pictures, () => foundPictures)
  await update($, pastes, () => foundPastes)
  await update($, enlarged, n => (foundPictures.some(one => one.n === n) ? n : ''))
}

async function unfold($: EngineInterface, paste: Paste): Promise<void> {
  const { text } = await $.prompt.read()
  const tag = [...text.matchAll(PASTE)].find(one => one[1] === paste.n)?.[0]
  if (tag) await $.prompt.fill({ text: text.replace(tag, () => paste.text), mode: 'replace' })
}

/** The columns that keep a picture's shape at this many rows: a terminal cell is about twice as tall as it is wide. */
function columnsFor(picture: Picture, rows: number, most: number): number {
  return Math.max(2, Math.min(most, Math.round((2 * rows * picture.width) / picture.height)))
}

export function attachments(on: On): void {
  on('prompt.edit', async ($, e, next) => {
    const box = await next(e)
    void follow($, box.text, false)
    return box
  })

  // A paste that Claude Code turned into a tag arrives here as its own change (`engine`), a recalled prompt as `history`.
  on('prompt.change', async ($, e, next) => {
    void follow($, e.text, e.origin.kind === 'engine')
    return next(e)
  })
}

/** The row above the prompt: the enlarged picture, the thumbnails and the buttons, or nothing. */
export async function attachmentsRow($: EngineInterface, e: RenderInput<'AbovePrompt'>): Promise<RenderNode | undefined> {
  const shown = await read($, pictures)
  const folded = await read($, pastes)
  const open = await read($, enlarged)
  if (!shown.length && !folded.length) return undefined
  const { Box, Button, Image, Text } = $.ui.resolve(e)
  const big = shown.find(picture => picture.n === open)
  // The band takes at most half the window. Leave room for the thumbnails and the list of background commands.
  const most = Math.max(2, e.props.bodyColumns - 4)
  const rows = big && Math.min(30, Math.max(4, e.props.maxRows - 8), Math.max(1, Math.floor((most * big.height) / big.width / 2)))
  const toggle = (n: string) => update($, enlarged, now => (now === n ? '' : n))
  return (
    <Box flexDirection="column">
      {big && rows && (
        <Button key="enlarged" plain label={`Close image ${big.n}`} onPress={() => toggle(big.n)}>
          <Image source={{ file: big.path, format: 'png' }} rows={rows} columns={columnsFor(big, rows, most)} alt={`image ${big.n}`} />
        </Button>
      )}
      <Box flexDirection="row" flexWrap="wrap" gap={2}>
        {shown.map(picture => (
          <Button key={`picture-${picture.n}`} plain label={`Image ${picture.n}`} onPress={() => toggle(picture.n)}>
            <Box flexDirection="row" gap={1}>
              <Text dimColor={open !== picture.n} bold={open === picture.n}>#{picture.n}</Text>
              <Image source={{ file: picture.path, format: 'png' }} rows={2} columns={columnsFor(picture, 2, 12)} alt="image" />
            </Box>
          </Button>
        ))}
        {folded.map(paste => (
          <Button key={`paste-${paste.n}`} label={`edit paste #${paste.n}`} onPress={() => unfold($, paste)} />
        ))}
      </Box>
    </Box>
  )
}
