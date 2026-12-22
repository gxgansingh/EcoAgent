import { setup as configure } from '../src/matrix.js'
import test from 'node:test'
import assert from 'node:assert/strict'
import { dataset, score, summarize, pairedIntervals, toCSV } from '../src/benchmark.js'

test('disjoint calibration and evaluation questions', () => {
  const rows = [...dataset('test'), ...dataset('calibration')]
  assert.equal(rows.length, new Set(rows.map((r) => r.query.trim().toLowerCase())).size)
  assert.equal(rows.length, new Set(rows.map((r) => r.id)).size)
})
test('multiple choice accepts labels or matching option text only', () => {
  const item = { category: 'choice', query: 'Which color? A) Green B) Blue C) Red', answers: ['B'] }
  for (const valid of ['b', 'B.', 'B) Blue', '(B)', ' B) blue. ']) assert.ok(score(valid, item))
  for (const invalid of ['blue', 'B) Red', 'A', 'A) Green or B) Blue', 'B and C'])
    assert.ok(!score(invalid, item))
})
test('normalize numeric last lines and Unicode, reject ambiguous substrings', () => {
  assert.ok(score('A = 2 × 4\n8.', { category: 'reasoning', answers: ['8'] }))
  assert.ok(!score('80', { category: 'reasoning', answers: ['8'] }))
  assert.ok(score('H₂O.', { category: 'qa', answers: ['H2O'] }))
  assert.ok(!score('Not Paris', { category: 'qa', answers: ['Paris'] }))
})
const result = (policy, joules, correct, status = 'completed', item = '1') => ({
  item,
  policy,
  joules,
  correct,
  status,
  ms: 1,
  tokens: 1
})
test('Pareto frontier handles ties, missing telemetry, rejections and dominated results', () => {
  const summary = summarize([
    result('a', 1, false),
    result('b', 2, true),
    result('c', 3, true),
    result('d', 2, true),
    result('e', null, true),
    result('f', 0, false, 'rejected'),
    result('g', 2, false)
  ])
  assert.deepEqual(
    summary.filter((r) => r.frontier).map((r) => r.policy),
    ['a', 'b', 'd']
  )
  assert.equal(summary.find((r) => r.policy === 'e').joules, null)
})
test('paired bootstrap treats repetitions as a single question and uses seed', () => {
  const rows = [result('eco', 5, true), result('large', 10, false)]
  const report = pairedIntervals([...rows, ...rows, ...rows], 42, 50)
  assert.deepEqual(report.large, {
    items: 1,
    draws: 50,
    deltaAccuracyPP95: [100, 100],
    energySavingsPct95: [50, 50]
  })
  assert.equal(pairedIntervals([result('eco', null, true), result('large', 2, true)], 42).large, undefined)
})
test('reject invalid experiment sizes, agree on defaults', () => {
  assert.throws(() => configure({ repeats: 0 }))
  assert.throws(() => configure({ seed: 2.5 }))
  assert.equal(configure().budget.maxOutput, 32)
  assert.equal(configure().repeats, 1)
})
test('CSV quotes multiline text and prevents spreadsheet formulas', () => {
  assert(!toCSV([{ query: 'private', answer: 'private' }], false).includes('private'))
  const csv = toCSV([{ query: '=2+4', answer: 'one\n"two"' }])
  assert.ok(csv.includes('"\'=2+4"'))
  assert.ok(csv.includes('"one\n""two"""'))
})
