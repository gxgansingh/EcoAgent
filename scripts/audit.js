import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { createHash } from 'node:crypto'
import { reports, folder, dataset, summarize, pairedIntervals, score } from '../src/benchmark.js'
import { legacyPolicies as policies, learn } from '../src/policy.js'
import { carbonMg } from '../src/energy.js'
import { loadCorpus } from '../src/retrieval.js'

const hash = (data) => createHash('sha256').update(JSON.stringify(data)).digest('hex')
const all = reports().filter((r) => !process.argv[2] || r.id === process.argv[2])
assert(all.length, 'No matching v3 reports to audit')
for (const r of all) {
  const read = (file) =>
    readFileSync(join(folder, r.id, file + '.jsonl'), 'utf8')
      .trim()
      .split(/\r?\n/)
      .filter(Boolean)
      .map((line) => JSON.parse(line))
  const rows = read('GreenAgentBench'),
    train = read('calibration')
  const test = dataset('test'),
    cal = r.calibrated ? dataset('calibration') : []
  assert.equal(hash(test), r.testHash, 'Evaluation data changed')
  assert.equal(hash(cal), r.calibrationHash, 'Calibration data changed')
  assert.equal(hash(loadCorpus()), r.corpusHash, 'Knowledge base changed')
  assert.equal(rows.length, r.repeats * test.length * policies.length)
  assert.equal(train.length, cal.length * (policies.length - 1))
  const ids = new Set(),
    profile = {}
  for (const row of [...train, ...rows]) {
    const key = [row.item, row.policy, row.pass].join('/')
    assert(!ids.has(key), 'Duplicate ' + key)
    ids.add(key)
    assert.equal(row.benchmark, r.id)
    assert.ok(row.pass >= 0 && row.pass <= r.repeats)
    assert.ok(policies.includes(row.policy) && (row.pass || row.policy !== 'eco'))
    const item = (row.pass ? test : cal).find((i) => i.id === row.item)
    assert.equal(row.query, item.query)
    assert.equal(row.context, item.context ?? '')
    assert.deepEqual(row.references, item.answers)
    assert.deepEqual(row.budget, r.budget)
    assert.equal(row.correct, row.status === 'completed' && score(row.answer, item))
    assert.equal(row.tokens, (row.input ?? 0) + row.output)
    if (row.route) assert(row.tokens <= r.budget.tokens)
    assert.equal(row.joules, row.cpuJ == null || row.gpuJ == null ? null : row.cpuJ + row.gpuJ)
    assert.equal(row.carbon, carbonMg(row.joules, r.budget.intensity))
    if (!row.pass) learn(profile, { ...row, kind: row.learningKind }, row.correct)
  }
  assert.deepEqual(profile, r.profile)
  assert.deepEqual(summarize(rows), r.summary)
  assert.deepEqual(pairedIntervals(rows, r.seed), r.paired)
  console.log('Verified', r.id, train.length, 'calibration runs,', rows.length, 'test runs')
}
