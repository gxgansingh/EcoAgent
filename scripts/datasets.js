import pinned from '../config/datasets.json' with { type: 'json' }
import { execFileSync } from 'node:child_process'
import { createHash } from 'node:crypto'
import { mkdirSync, writeFileSync, existsSync, readFileSync } from 'node:fs'
import { join } from 'node:path'
import { root } from '../src/models.js'
import { unsafeInstruction, cleanText } from '../src/guards.js'

const dir = join(root, 'storage', 'datasets')
mkdirSync(dir, { recursive: true })
const sources = [
  ['gsm8k', 'openai/gsm8k', 'main', 'train', 'reasoning', 'MIT'],
  ['mmlu', 'cais/mmlu', 'all', 'validation', 'choice', 'MIT'],
  ['hotpotqa', 'hotpotqa/hotpot_qa', 'distractor', 'train', 'qa', 'CC BY-SA 4.0']
]
const digest = (bytes) => createHash('sha256').update(bytes).digest('hex')
const manifest = []
for (const [name, repo, config, split, category, license] of sources) {
  const path = join(dir, name + '.jsonl')
  if (!existsSync(path)) {
    const rows = [],
      seen = new Set()
    for (let offset = 0; offset < 1000 && rows.length < 300; offset += 100) {
      const params = new URLSearchParams({ dataset: repo, config, split, offset, length: 100 })
      const raw = execFileSync(
        process.platform === 'win32' ? 'curl.exe' : 'curl',
        [
          '-fsSL',
          '--retry',
          '3',
          '--max-time',
          '90',
          'https://datasets-server.huggingface.co/rows?' + params
        ],
        { maxBuffer: 20_000_000, windowsHide: true }
      )
      for (const { row: r, row_idx } of JSON.parse(raw).rows) {
        let query = cleanText(r.question),
          answer = r.answer,
          documents
        if (!query || seen.has(query) || unsafeInstruction(query) || query.length > 4000) continue
        seen.add(query)
        if (name === 'mmlu') {
          if (r.choices.length !== 4 || ![0, 1, 2, 3].includes(answer)) continue
          query += '\n' + r.choices.map((v, i) => 'ABCD'[i] + ') ' + v).join('\n')
          answer = 'ABCD'[answer]
        } else if (name === 'gsm8k') {
          answer = r.answer.split('####').at(-1).trim().replaceAll(',', '')
          if (!/^-?\d+(\.\d+)?$/.test(answer)) continue
        } else {
          documents = r.context.title
            .map((title, i) => ({
              title: cleanText(title),
              id: name + '-' + row_idx + '-' + i,
              text: cleanText(r.context.sentences[i].join(' ')).slice(0, 1400)
            }))
            .filter((d) => !unsafeInstruction(d.title + ' ' + d.text))
        }
        if (query.length > 6000 || unsafeInstruction(query) || !answer) continue
        rows.push({
          id: name + '-' + row_idx,
          dataset: name,
          category,
          query,
          documents,
          answers: [String(answer)]
        })
        if (rows.length === 300) break
      }
      console.log(name, rows.length)
    }
    if (rows.length !== 300) throw Error('Incomplete dataset ' + name)
    writeFileSync(path, rows.map((r) => JSON.stringify(r)).join('\n') + '\n', { flag: 'wx' })
  }
  const bytes = readFileSync(path)
  manifest.push({
    name,
    repo,
    config,
    split,
    license,
    sha256: digest(bytes),
    rows: bytes.toString().trim().split('\n').length
  })
}
const file = join(dir, 'manifest.json')
if (JSON.stringify(pinned) !== JSON.stringify(manifest))
  throw Error('The data differs from the reviewed dataset fingerprints in config/datasets.json.')
if (existsSync(file) && JSON.stringify(JSON.parse(readFileSync(file))) !== JSON.stringify(manifest))
  throw Error('Dataset checksums have changed. Inspect the local files before use.')
writeFileSync(file, JSON.stringify(manifest, null, 2))
console.table(manifest.map(({ name, rows, split }) => ({ name, rows, split })))
