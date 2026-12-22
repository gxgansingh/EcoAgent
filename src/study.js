import { writeFileSync, readFileSync, existsSync, readdirSync, appendFileSync } from 'node:fs'
import { join } from 'node:path'
import { collect, readRows, output, validId } from './matrix.js'
import { reports as oldReports, summarize, pairedIntervals, score, toCSV } from './benchmark.js'
import { hash, shuffle, evaluate } from './suite.js'
import { trainModel, analyzeTest } from './analysis.js'

export function reports() {
  const recent = existsSync(output)
    ? readdirSync(output)
        .filter((id) => validId(id) && existsSync(join(output, id, 'report.json')))
        .map((id) => JSON.parse(readFileSync(join(output, id, 'report.json'))))
    : []
  return [...recent, ...oldReports()].sort((a, b) => b.id.localeCompare(a.id))
}
export const sumEnergy = (rows) =>
  rows.every((r) => r.joules != null) ? rows.reduce((t, r) => t + r.joules, 0) : null
export function reportFrom(meta, rows, adaptive, router) {
  const test = rows.filter((row) => row.split === 'test')
  const measured = [...test, ...adaptive]
  const training = rows.filter((row) => row.split !== 'test')
  const { options } = meta
  const byCategory = {},
    byDataset = {},
    routes = {}
  for (const [key, values] of Map.groupBy(measured, (r) => r.category)) byCategory[key] = summarize(values)
  for (const [key, values] of Map.groupBy(measured, (r) => r.dataset)) byDataset[key] = summarize(values)
  for (const r of adaptive) routes[r.route || 'rejected'] = (routes[r.route || 'rejected'] || 0) + 1
  const details = analyzeTest(measured, router, options)
  return {
    ...meta,
    seed: options.seed,
    repeats: options.repeats,
    calibrated: options.calibrate,
    budget: { ...options.budget, quality: router.quality },
    router,
    byCategory,
    byDataset,
    routes,
    calibration: training.length,
    calibrationJ: sumEnergy(training),
    sampleCount: measured.length,
    questions: adaptive.length / options.repeats,
    ...details,
    paired: pairedIntervals(measured, options.seed),
    matrixHash: hash(rows),
    adaptiveHash: hash(adaptive)
  }
}
export async function benchmark(runtime, config, progress = () => {}, signal, continuation) {
  const matrix = await collect(runtime, config, progress, signal, continuation)
  const { meta, dir, sets, rows } = matrix
  const { options } = meta
  const router = trainModel(rows, options)
  const path = join(dir, 'adaptive.jsonl')
  const adaptive = existsSync(path) ? readRows(dir, 'adaptive') : []
  let position = 0
  const total = sets.test.length * options.repeats
  for (let pass = 1; pass <= options.repeats; pass++) {
    for (const item of shuffle(sets.test, options.seed + pass)) {
      signal?.throwIfAborted()
      if (position < adaptive.length) {
        const r = adaptive[position++]
        if (r.item !== item.id || r.pass !== pass || r.routerVersion !== router.version)
          throw Error('Adaptive checkpoint mismatch.')
        continue
      }
      progress({ phase: 'Adaptive inference', current: position, total, pass, policy: 'eco', item: item.id })
      const row = await evaluate(
        matrix.runtime,
        item,
        'eco',
        { ...options.budget, quality: router.quality },
        {
          profile: router.profile,
          version: router.version,
          verify: options.verify,
          reasoning: options.reasoning,
          signal
        }
      )
      signal?.throwIfAborted()
      Object.assign(row, {
        benchmark: meta.id,
        split: 'test',
        pass,
        correct: row.status === 'completed' && score(row.answer, item)
      })
      appendFileSync(path, JSON.stringify(row) + '\n')
      adaptive.push(row)
      position++
    }
  }
  progress({ phase: 'Computing comparisons', current: total, total })
  const report = { ...reportFrom(meta, rows, adaptive, router), finished: new Date().toISOString() }
  const scored = [...rows.filter((r) => r.split === 'test'), ...adaptive]
  const save = (name, values) =>
    writeFileSync(join(dir, name + '.jsonl'), values.map((v) => JSON.stringify(v)).join('\n') + '\n')
  save(
    'calibration',
    rows.filter((r) => r.split !== 'test')
  )
  save('GreenAgentBench', scored)
  writeFileSync(join(dir, 'GreenAgentBench.csv'), toCSV(scored))
  writeFileSync(join(dir, 'report.json'), JSON.stringify(report, null, 2))
  return report
}
