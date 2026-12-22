import { readFileSync, writeFileSync, existsSync } from 'node:fs'
import { join } from 'node:path'
import { parseArgs } from 'node:util'
import { output, validId, stability, stabilityStats, readRows } from '../src/matrix.js'
import { loadEngine } from '../src/inference.js'
import { loadCorpus } from '../src/retrieval.js'
import { createMeter, measureIdle } from '../src/energy.js'
import { trainModel } from '../src/analysis.js'
import { suiteData, evaluate, shuffle, hash } from '../src/suite.js'
import { policies } from '../src/policy.js'
import { score, summarize } from '../src/benchmark.js'

const {
  values: { run }
} = parseArgs({ options: { run: { type: 'string' } } })
if (!validId(run)) throw Error('Provide --run followed by the completed experiment ID.')
const dir = join(output, run)
const report = JSON.parse(readFileSync(join(dir, 'report.json')))
const path = join(dir, 'repeat-sample.json')
if (existsSync(path)) throw Error('This experiment already has a repeat sample.')
const { suite, size, seed, budget, verify, reasoning } = report.options
const sets = suiteData(suite, size, seed)
const corpus = suite === 'local' ? loadCorpus() : []
const matrix = readRows(dir, 'matrix')
const router = trainModel(matrix, report.options)
if (
  report.matrixHash !== hash(matrix) ||
  report.dataHash !== hash(sets) ||
  hash(corpus) !== report.corpusHash ||
  router.version !== report.router.version
)
  throw Error('Experiment integrity check failed.')
const items = [...Map.groupBy(sets.test, (v) => v.dataset).values()].flatMap((g, i) =>
  shuffle(g, seed + 499 + i).slice(0, suite === 'public' ? 3 : 9)
)
const meter = createMeter()
let engine
try {
  const idle = await measureIdle(meter)
  engine = await loadEngine(console.log)
  if (
    hash(engine.info.devices) !== hash(report.hardware.devices) ||
    engine.info.backend !== report.hardware.backend
  )
    throw Error('Device mismatch')
  const runtime = { engine, meter, idle, corpus }
  const repeatability = await stability(runtime)
  const rows = []
  for (let pass = 1; pass <= 3; pass++) {
    for (const item of shuffle(items, seed + pass + 500)) {
      for (const policy of shuffle(policies, seed + rows.length + 501)) {
        const eco = policy === 'eco'
        const row = await evaluate(
          runtime,
          item,
          policy,
          eco ? { ...budget, quality: router.quality } : budget,
          { reasoning, verify, profile: eco ? router.profile : {}, version: eco ? router.version : 'local' }
        )
        rows.push({
          ...row,
          pass,
          split: 'repeat',
          benchmark: run,
          correct: row.status === 'completed' && score(row.answer, item)
        })
      }
    }
    console.log('Repeat', pass, rows.length)
  }
  const within = [...Map.groupBy(rows, (r) => r.item + '/' + r.policy)].map(([key, g]) => {
    const { n, mean, sd, cv } = stabilityStats(g)
    return { key, n, mean, sd, cv }
  })
  const summary = summarize(rows)
  writeFileSync(
    path,
    JSON.stringify(
      {
        id: run,
        items: items.map((i) => i.id),
        idle,
        repeatability,
        summary,
        within,
        rows,
        rowsHash: hash(rows)
      },
      null,
      2
    ),
    { flag: 'wx' }
  )
  console.log('Independent probe CV', repeatability.cv)
  console.table(
    summary.map(({ policy, accuracy, joules, energySD }) => ({ policy, accuracy, joules, energySD }))
  )
} finally {
  meter.close()
  await engine?.close()
}
