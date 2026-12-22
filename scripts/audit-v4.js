import assert from 'node:assert/strict'
import { join } from 'node:path'
import { readFileSync, existsSync, readdirSync } from 'node:fs'
import { readRows, output, validId, setup, stabilityStats } from '../src/matrix.js'
import { hash, suiteData, readyForPublic } from '../src/suite.js'
import { fixed, validate } from '../src/policy.js'
import { reportFrom } from '../src/study.js'
import { trainModel } from '../src/analysis.js'
import { loadCorpus } from '../src/retrieval.js'
import { score, toCSV, summarize } from '../src/benchmark.js'
import { carbonMg, subtractIdle } from '../src/energy.js'
import { models } from '../src/models.js'

const selected = process.argv[2]
const ids = existsSync(output)
  ? readdirSync(output).filter(
      (id) => validId(id) && existsSync(join(output, id, 'report.json')) && (!selected || selected === id)
    )
  : []
if (!ids.length) {
  if (selected) throw Error('No matching v4 report')
  console.log('No completed v4 reports yet.')
}
for (const id of ids) {
  const dir = join(output, id)
  const load = (name) => JSON.parse(readFileSync(join(dir, name + '.json')))
  const r = load('report'),
    meta = load('plan')
  const { suite, size, seed, repeats, budget } = setup(meta.options)
  const sets = suite === 'local' || readyForPublic() ? suiteData(suite, size, seed) : null
  const matrix = readRows(dir, 'matrix'),
    adaptive = readRows(dir, 'adaptive')
  const test = [...matrix.filter((row) => row.split === 'test'), ...adaptive]
  const training = matrix.filter((row) => row.split !== 'test')
  assert.equal(id, meta.id)
  assert.deepEqual(meta.models, models)
  if (sets) assert.equal(hash(sets), meta.dataHash, 'Dataset has changed')
  assert.equal(hash(suite === 'local' ? loadCorpus() : []), meta.corpusHash)
  assert.equal(matrix.length, meta.total)
  assert.equal(hash(matrix), r.matrixHash)
  assert.equal(hash(adaptive), r.adaptiveHash)
  assert.equal(hash(readRows(dir, 'calibration')), hash(training))
  assert.equal(hash(readRows(dir, 'GreenAgentBench')), hash(test))
  assert.equal(
    readFileSync(join(dir, 'GreenAgentBench.csv'), 'utf8').replace(/\r\n/g, '\n'),
    toCSV(test).replace(/\r\n/g, '\n')
  )
  const expected = sets
    ? Object.fromEntries(Object.entries(sets).map(([split, group]) => [split, group.length]))
    : { train: (size * 9) / 5, validation: (size * 3) / 5, test: (size * 3) / 5 }
  const seen = new Set(),
    splits = new Map(),
    questions = new Map()
  const router = trainModel(matrix, meta.options)
  const { probes, ...probe } = meta.repeatability
  assert.deepEqual(stabilityStats(probes), probe)
  for (const row of [...matrix, ...adaptive]) {
    const { item, policy, pass, split, queryHash } = row
    assert.equal(row.benchmark, id)
    assert(!('query' in row || 'context' in row || 'hits' in row || 'references' in row))
    assert.ok(Object.hasOwn(expected, split))
    assert.ok(Number.isInteger(pass) && pass >= 1 && pass <= (split === 'test' ? repeats : 1))
    assert(!splits.has(item) || splits.get(item) === split)
    assert(!questions.has(queryHash) || questions.get(queryHash) === item)
    questions.set(queryHash, item)
    splits.set(item, split)
    const key = [item, policy, pass].join('/')
    assert(!seen.has(key), 'Duplicate ' + key)
    seen.add(key)
    const adaptiveRow = policy === 'eco'
    if (adaptiveRow) {
      assert.equal(split, 'test')
      assert.equal(row.routerVersion, router.version)
    } else assert(fixed.includes(policy))
    assert.deepEqual(row.budget, { ...budget, quality: adaptiveRow ? router.quality : budget.quality })
    if (sets) {
      const q = sets[split].find((x) => x.id === item)
      assert(q)
      assert.equal(hash(validate(q).query), queryHash)
      assert.equal(row.correct, row.status === 'completed' && score(row.answer, q))
    }
    assert(row.attempts.length <= (adaptiveRow && meta.options.verify ? 2 : 1))
    assert.equal(
      row.tokens,
      row.attempts.reduce((n, a) => n + a.input + a.output, 0)
    )
    assert(row.tokens <= budget.tokens && row.output <= budget.maxOutput)
    assert.equal(
      row.grossJ,
      row.grossCpuJ == null || row.grossGpuJ == null ? null : row.grossCpuJ + row.grossGpuJ
    )
    const net = subtractIdle(
      { ms: row.ms, cpuJ: row.grossCpuJ, gpuJ: row.grossGpuJ, joules: row.grossJ },
      meta.idle
    )
    for (const k of ['cpuJ', 'gpuJ', 'joules', 'belowIdle']) assert.equal(row[k], net[k])
    assert.equal(row.carbon, carbonMg(row.joules, budget.intensity))
  }
  for (const [split, n] of Object.entries(expected)) {
    const items = [...splits].filter(([, v]) => v === split)
    assert.equal(items.length, n)
    for (const [item] of items) {
      for (let i = 1; i <= (split === 'test' ? repeats : 1); i++) {
        for (const policy of split === 'test' ? [...fixed, 'eco'] : fixed)
          assert(seen.has([item, policy, i].join('/')))
      }
    }
  }
  assert.equal(adaptive.length, expected.test * repeats)
  assert.equal(questions.size, splits.size)
  if (existsSync(join(dir, 'repeat-sample.json'))) {
    const sample = load('repeat-sample')
    assert.equal(hash(sample.rows), sample.rowsHash)
    assert.deepEqual(summarize(sample.rows), sample.summary)
    assert.equal(sample.rows.length, sample.items.length * 7 * 3)
    for (const { key, n, mean, sd, cv } of sample.within) {
      const group = sample.rows.filter((r) => r.item + '/' + r.policy === key)
      assert.deepEqual(
        group.map((r) => r.pass),
        [1, 2, 3]
      )
      const { pass, ...stats } = stabilityStats(group)
      assert.deepEqual(stats, { n, mean, sd, cv })
    }
    for (const row of sample.rows) {
      assert.equal(splits.get(row.item), 'test')
      if (sets)
        assert.equal(
          row.correct,
          row.status === 'completed' &&
            score(
              row.answer,
              sets.test.find((q) => q.id === row.item)
            )
        )
    }
    console.log('Verified', sample.rows.length, 'independent repeat runs')
  }
  const rebuilt = reportFrom(meta, matrix, adaptive, router)
  assert.equal(hash({ ...rebuilt, finished: r.finished }), hash(r), 'Report metrics changed')
  console.log(
    'Verified',
    id,
    matrix.length,
    'fixed calls,',
    adaptive.length,
    'adaptive requests.',
    sets ? 'References rescored.' : 'Run npm run datasets to also rescore public references.'
  )
  console.table(
    rebuilt.summary.map(({ policy, correct, n, joules, frontier }) => ({
      policy,
      correct,
      n,
      meanJ: joules?.toFixed(3),
      frontier
    }))
  )
}
