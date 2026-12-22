import { readFileSync, readdirSync, existsSync } from 'node:fs'
import { join } from 'node:path'
import { policies } from './policy.js'
import { root } from './models.js'

export const folder = join(root, 'storage', 'benchmarks', 'v3')
export const dataset = (split) =>
  readFileSync(join(root, 'data', split + '.jsonl'), 'utf8')
    .trim()
    .split(/\r?\n/)
    .map((line) => JSON.parse(line))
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
    if (pairs.length !== items.size || !pairs.length || pairs.every((p) => p[2] <= 0)) continue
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
      if (energyB > 0) savings.push(100 * (1 - energyA / energyB))
    }
    const interval = (values) => {
      values.sort((a, b) => a - b)
      return [0.025, 0.975].map((q) => values[Math.floor(q * (values.length - 1))])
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

export function toCSV(rows, includeText = true) {
  const fields =
    'benchmark pass item category timestamp policy route model kind status reason query answer correct input output tokens saved ms cpuJ gpuJ gpuSamples shortWindow joules carbon grossCpuJ grossGpuJ grossJ idleCpuW idleGpuW gpuMethod belowIdle routingMs carbonUnit dataset split'
      .split(' ')
      .filter((k) => includeText || !['query', 'answer'].includes(k))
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
