import { readFileSync, mkdirSync, writeFileSync, readdirSync, existsSync } from 'node:fs'
import { join } from 'node:path'
import { createHash } from 'node:crypto'
import { cpus, platform, release } from 'node:os'
import { infer } from './agent.js'
import { policies, analyze, learn, settings, validate, InputError } from './policy.js'
import { models, root } from './models.js'

export const folder = join(root, 'storage', 'benchmarks', 'v3')
export const dataset = (split) =>
  readFileSync(join(root, 'data', split + '.jsonl'), 'utf8')
    .trim()
    .split(/\r?\n/)
    .map((line) => JSON.parse(line))
const hash = (data) => createHash('sha256').update(JSON.stringify(data)).digest('hex')
const normalize = (text) =>
  text
    .normalize('NFKC')
    .toLowerCase()
    .trim()
    .replace(/\s+/g, ' ')
    .replace(/[.!。]+$/, '')
    .trim()
export function score(answer, item) {
  let actual = normalize(answer)
  if (item.category === 'choice') {
    const match = actual.match(/^\(?([a-z])(?:[.)]\s*(.*))?$/)
    if (!match) return false
    const [, letter, suffix] = match
    if (suffix) {
      const choices = [...item.query.matchAll(/\b([A-Z])[.)]\s*(.*?)(?=\s+[A-Z][.)]\s|$)/g)]
      if (!choices.some(([, label, text]) => label.toLowerCase() === letter && normalize(text) === suffix))
        return false
    }
    actual = letter
  }
  if (item.category === 'reasoning') {
    const last = normalize(answer.trim().split(/\r?\n/).at(-1))
    if (/^-?\d+(\.\d+)?$/.test(last)) actual = last
  }
  return item.answers.some((s) => normalize(s) === actual)
}

// Pair by item, averaging decoding repeats before resampling. These intervals
// characterize sensitivity to this question set, not uncertainty in the meters.
export function pairedIntervals(rows, seed, draws = 5000) {
  const results = {}
  const items = Map.groupBy(rows, (r) => r.item)
  for (const policy of policies.slice(1)) {
    const pairs = []
    for (const group of items.values()) {
      const a = group.filter((r) => r.policy === 'eco'),
        b = group.filter((r) => r.policy === policy)
      if (
        !a.length ||
        a.length !== b.length ||
        [...a, ...b].some((r) => r.joules == null || r.status === 'rejected')
      )
        continue
      pairs.push([
        mean(a.map((r) => Number(r.correct))) - mean(b.map((r) => Number(r.correct))),
        mean(a.map((r) => r.joules)),
        mean(b.map((r) => r.joules))
      ])
    }
    if (pairs.length !== items.size || !pairs.length) continue
    const delta = [],
      savings = []
    let state = seed
    for (let draw = 0; draw < draws; draw++) {
      let diff = 0,
        energyA = 0,
        energyB = 0
      for (let i = 0; i < pairs.length; i++) {
        state = (Math.imul(1664525, state) + 1013904223) >>> 0
        const [d, e, b] = pairs[Math.floor((state / 4294967296) * pairs.length)]
        diff += d
        energyA += e
        energyB += b
      }
      delta.push((100 * diff) / pairs.length)
      savings.push(100 * (1 - energyA / energyB))
    }
    const interval = (values) => {
      values.sort((a, b) => a - b)
      return [0.025, 0.975].map((q) => values[Math.floor(q * (draws - 1))])
    }
    results[policy] = {
      items: pairs.length,
      draws,
      deltaAccuracyPP95: interval(delta),
      energySavingsPct95: interval(savings)
    }
  }
  return results
}

function shuffle(rows, random) {
  const copy = [...rows]
  for (let i = copy.length - 1; i > 0; i--) {
    const j = Math.floor(random() * (i + 1))
    ;[copy[i], copy[j]] = [copy[j], copy[i]]
  }
  return copy
}

const mean = (values) => values.reduce((a, b) => a + b, 0) / values.length
export function summarize(rows) {
  const summary = [...new Set(rows.map((r) => r.policy))].map((policy) => {
    const set = rows.filter((r) => r.policy === policy)
    const n = set.length
    const done = set.filter((r) => r.status === 'completed').length
    const measured = set.filter((r) => r.joules != null).length
    const avg = (key) => (set.every((r) => Number.isFinite(r[key])) ? mean(set.map((r) => r[key])) : null)
    const values = set.map((r) => r.joules)
    const joules = avg('joules')
    const correct = set.filter((r) => r.correct).length
    return {
      policy,
      n,
      correct,
      accuracy: correct / n,
      done,
      measured,
      joules,
      ms: avg('ms'),
      tokens: avg('tokens'),
      carbon: avg('carbon'),
      cpuJ: avg('cpuJ'),
      gpuJ: avg('gpuJ'),
      energySD:
        joules != null && n > 1
          ? Math.sqrt(values.reduce((t, v) => t + (v - joules) ** 2, 0) / (n - 1))
          : null,
      p95Ms: set.map((r) => r.ms).sort((a, b) => a - b)[Math.ceil(n * 0.95) - 1],
      short: set.filter((r) => r.shortWindow).length,
      limited: set.filter((r) => r.status === 'limited').length,
      rejected: set.filter((r) => r.status === 'rejected').length
    }
  })
  // Missing telemetry or skipped requests must never win by consuming zero.
  const valid = summary.filter((s) => s.joules != null && s.rejected === 0)
  for (const a of summary)
    a.frontier =
      valid.includes(a) &&
      !valid.some(
        (b) =>
          b.joules <= a.joules && b.accuracy >= a.accuracy && (b.joules < a.joules || b.accuracy > a.accuracy)
      )
  return summary
}

export function configure({ repeats = 3, seed = 42, budget, calibrate = true } = {}) {
  if (
    !Number.isInteger(repeats) ||
    repeats < 1 ||
    repeats > 20 ||
    !Number.isInteger(seed) ||
    seed < 0 ||
    seed > 4294967295 ||
    typeof calibrate !== 'boolean'
  )
    throw new InputError('Use 1–20 passes and a 32-bit unsigned seed.')
  return { repeats, seed, calibrate, budget: settings({ maxOutput: 128, ...budget }) }
}

export async function benchmark(runtime, config = {}, progress = () => {}, signal) {
  const { repeats, seed, budget, calibrate } = configure(config)
  const train = calibrate ? dataset('calibration') : [],
    test = dataset('test')
  const seen = new Set()
  for (const item of [...train, ...test]) {
    validate(item)
    const key = normalize(item.query)
    if (
      seen.has(key) ||
      !item.answers.length ||
      !item.answers.every((a) => typeof a === 'string' && a.trim())
    )
      throw Error('Duplicate question or missing reference at ' + item.id)
    seen.add(key)
  }
  let state = seed
  const random = () => (state = (Math.imul(state, 1664525) + 1013904223) >>> 0) / 4294967296
  const start = new Date()
  const id = start.toISOString().replace(/[-:.]/g, '')
  const rows = [],
    training = [],
    profile = {}
  const total = train.length * 4 + test.length * repeats * 5
  async function run(item, policy, pass) {
    signal?.throwIfAborted()
    progress({
      current: rows.length + training.length,
      total,
      phase: pass ? 'Evaluating' : 'Calibrating',
      policy,
      item: item.id,
      pass
    })
    // Only problem text and context reach the router. Score after decoding.
    const row = await infer(
      runtime,
      { query: item.query, context: item.context, policy, budget },
      { exam: true, profile, signal }
    )
    signal?.throwIfAborted()
    const correct = row.status === 'completed' && score(row.answer, item)
    Object.assign(row, {
      benchmark: id,
      item: item.id,
      category: item.category,
      pass,
      correct,
      references: item.answers
    })
    if (pass) rows.push(row)
    else {
      // Label all calibration outcomes with the adaptive analyzer, outside the
      // timed fixed-policy call. No gold labels enter the feature extractor.
      row.learningKind = analyze(row.query, row.context, runtime.corpus).kind
      learn(profile, { ...row, kind: row.learningKind }, correct)
      training.push(row)
    }
  }
  for (const item of shuffle(train, random))
    for (const policy of shuffle(policies.slice(1), random)) await run(item, policy, 0)
  // Keep the evaluation order identical with and without calibration.
  state = seed
  for (let pass = 1; pass <= repeats; pass++) {
    for (const item of shuffle(test, random))
      for (const policy of shuffle(policies, random)) await run(item, policy, pass)
  }
  const report = {
    id,
    protocol: 3,
    started: start.toISOString(),
    finished: new Date().toISOString(),
    seed,
    repeats,
    budget,
    profile,
    calibrated: calibrate,
    hardware: {
      cpu: cpus()[0].model,
      os: platform() + ' ' + release(),
      node: process.version,
      ...runtime.engine.info,
      meters: runtime.meter.sources
    },
    models,
    corpusHash: hash(runtime.corpus),
    testHash: hash(test),
    calibrationHash: hash(train),
    questions: test.length,
    calibration: training.length,
    summary: summarize(rows),
    byCategory: {},
    routes: {},
    sampleCount: rows.length
  }
  for (const label of new Set(test.map((i) => i.category)))
    report.byCategory[label] = summarize(rows.filter((r) => r.category === label))
  for (const r of rows.filter((r) => r.policy === 'eco'))
    report.routes[r.route || 'rejected'] = (report.routes[r.route || 'rejected'] || 0) + 1
  report.paired = pairedIntervals(rows, seed)
  const dir = join(folder, id)
  mkdirSync(dir, { recursive: true })
  for (const [name, set] of Object.entries({ calibration: training, GreenAgentBench: rows })) {
    writeFileSync(join(dir, name + '.jsonl'), set.map((row) => JSON.stringify(row)).join('\n') + '\n')
  }
  writeFileSync(join(dir, 'GreenAgentBench.csv'), toCSV(rows))
  writeFileSync(join(dir, 'report.json'), JSON.stringify(report, null, 2))
  return report
}

export function toCSV(rows) {
  const fields =
    'benchmark pass item category timestamp policy route model kind status reason query answer correct input output tokens saved ms cpuJ gpuJ gpuSamples shortWindow joules carbon'.split(
      ' '
    )
  const cell = (v) => {
    const s = String(v ?? '')
    return '"' + (typeof v === 'string' && /^\s*[=+@-]/.test(s) ? "'" : '') + s.replaceAll('"', '""') + '"'
  }
  return [fields.join(','), ...rows.map((row) => fields.map((k) => cell(row[k])).join(','))].join('\r\n')
}
export function reports() {
  if (!existsSync(folder)) return []
  return readdirSync(folder)
    .filter((id) => /^\d{8}T\d{9}Z$/.test(id) && existsSync(join(folder, id, 'report.json')))
    .sort()
    .reverse()
    .map((id) => JSON.parse(readFileSync(join(folder, id, 'report.json'), 'utf8')))
}
