import pinned from '../config/datasets.json' with { type: 'json' }
import { readFileSync, existsSync } from 'node:fs'
import { join } from 'node:path'
import { createHash } from 'node:crypto'
import { root } from './models.js'
import { analyze, validate, InputError } from './policy.js'
import { infer } from './agent.js'

export const hash = (data) => createHash('sha256').update(JSON.stringify(data)).digest('hex')
export const suiteDir = join(root, 'storage', 'datasets')
export const readyForPublic = () => existsSync(join(suiteDir, 'manifest.json'))
export function shuffle(items, seed) {
  let state = seed >>> 0
  const copy = [...items]
  for (let i = items.length - 1; i > 0; i--) {
    state = (Math.imul(1664525, state) + 1013904223) >>> 0
    const j = Math.floor((state / 4294967296) * (i + 1))
    ;[copy[i], copy[j]] = [copy[j], copy[i]]
  }
  return copy
}
export function splitSets(groups, size, seed) {
  const result = { train: [], validation: [], test: [] }
  for (const group of groups) {
    const rows = shuffle(group, seed).slice(0, size)
    if (rows.length !== size || size % 5 !== 0)
      throw new InputError('Use a multiple of five within the available data.')
    result.train.push(...rows.slice(0, (3 * size) / 5))
    result.validation.push(...rows.slice((3 * size) / 5, (4 * size) / 5))
    result.test.push(...rows.slice((4 * size) / 5))
  }
  return result
}
export function suiteData(suite, size, seed) {
  let result
  if (suite === 'public') {
    if (!readyForPublic()) throw new InputError('Run npm run datasets first.')
    const manifest = JSON.parse(readFileSync(join(suiteDir, 'manifest.json')))
    if (hash(pinned) !== hash(manifest))
      throw new InputError('Dataset manifest differs from the pinned version.')
    const groups = ['gsm8k', 'mmlu', 'hotpotqa'].map((name) => {
      const bytes = readFileSync(join(suiteDir, name + '.jsonl'))
      if (createHash('sha256').update(bytes).digest('hex') !== manifest.find((m) => m.name === name)?.sha256)
        throw new InputError('Dataset mismatch for ' + name)
      return bytes
        .toString()
        .trim()
        .split(/\r?\n/)
        .map((line) => JSON.parse(line))
    })
    result = splitSets(groups, size, seed)
  } else {
    const load = (split) =>
      readFileSync(join(root, 'data', split + '.jsonl'), 'utf8')
        .trim()
        .split(/\r?\n/)
        .map((line) => {
          const row = JSON.parse(line)
          return { ...row, id: split + '-' + row.id, dataset: 'local' }
        })
    result = { train: load('calibration'), validation: load('development'), test: load('test') }
  }
  const seen = new Set()
  for (const item of Object.values(result).flat()) {
    const key = validate(item).query.toLowerCase().replace(/\s+/g, ' ')
    if (
      seen.has(key) ||
      !item.answers?.length ||
      item.answers.some((a) => typeof a !== 'string' || !a.trim())
    )
      throw new InputError('Invalid or repeated item ' + item.id)
    seen.add(key)
  }
  return result
}
export function environment(runtime, item) {
  const corpus =
    item.dataset === 'local' ? runtime.corpus : (item.documents || []).map((d) => ({ ...d, external: true }))
  return { ...runtime, corpus }
}
export function expectedKind(runtime, item) {
  return analyze(item.query, item.context || '', environment(runtime, item).corpus).kind
}
export async function evaluate(runtime, item, policy, budget, options = {}) {
  const numeric = item.category === 'reasoning'
  const row = await infer(
    environment(runtime, item),
    { query: item.query, context: item.context, policy, budget },
    {
      ...options,
      exam: true,
      numeric,
      format: numeric && !options.reasoning ? 'number' : item.category === 'choice' ? 'choice' : undefined
    }
  )
  const learningKind = expectedKind(runtime, item)
  // Export question IDs, not private local snippets or the user's prompt history.
  const { context, hits, query, ...metrics } = row
  return {
    ...metrics,
    item: item.id,
    dataset: item.dataset,
    category: item.category,
    learningKind,
    sourceIds: hits.map((h) => h.id),
    queryHash: hash(query)
  }
}
