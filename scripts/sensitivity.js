import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { folder, reports } from '../src/benchmark.js'
import { legacyPolicies as policies } from '../src/policy.js'

// Exploratory diagnostic only. Keep the benchmark's primary labels immutable.
for (const report of reports()) {
  const rows = readFileSync(join(folder, report.id, 'GreenAgentBench.jsonl'), 'utf8')
    .trim()
    .split(/\r?\n/)
    .map((line) => JSON.parse(line))
  const math = rows.filter((r) => r.category === 'reasoning')
  function lastNumber(r) {
    const match = r.answer.match(/-?\d+(?:\.\d+)?/g)?.at(-1)
    return r.status === 'completed' && match != null && r.references.some((s) => Number(s) === Number(match))
  }
  console.log(report.id)
  console.table(
    policies.map((policy) => {
      const group = math.filter((r) => r.policy === policy)
      return {
        policy,
        attempts: group.length,
        exact: group.filter((r) => r.correct).length,
        lastNumber: group.filter(lastNumber).length,
        limited: group.filter((r) => r.status === 'limited').length
      }
    })
  )
}
