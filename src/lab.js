import { randomUUID } from 'node:crypto'
import { hash } from './suite.js'
import { privateRow, redact } from './guards.js'
import { infer } from './agent.js'
import { carbonMg, subtractIdle } from './energy.js'

// Optional cache lives only as long as the server. The corpus and engine are immutable during a session.
export function labCache(capacity = 64, ttl = 300000) {
  const entries = new Map()
  return {
    clear() {
      entries.clear()
    },
    async run(runtime, request, options = {}) {
      if (!options.cache || [request.query, request.context].some((t) => redact(t) !== t))
        return infer(runtime, request, options)
      const start = runtime.meter.start()
      const key = hash([request, options.version, options.verify])
      const now = Date.now()
      for (const [id, value] of entries) if (value.expiry <= now) entries.delete(id)
      const found = entries.get(key)
      const measured = subtractIdle(start(true), runtime.idle)
      if (found) {
        const { answer, kind, difficulty, needsDocuments, routerVersion, model, route } = found
        return {
          ...request,
          id: randomUUID(),
          timestamp: new Date().toISOString(),
          ...measured,
          answer,
          kind,
          difficulty,
          needsDocuments,
          routerVersion,
          model,
          route,
          input: 0,
          output: 0,
          tokens: 0,
          saved: 0,
          attempts: [],
          cached: true,
          status: 'completed',
          reason: 'cache',
          candidates: [],
          hits: [],
          violations: [],
          why: 'Reused a recent answer with matching settings. No model ran.',
          verified: measured.joules != null,
          carbon: carbonMg(measured.joules, request.budget.intensity),
          carbonUnit: 'mg CO2'
        }
      }
      const row = await infer(runtime, request, options)
      if (row.status === 'completed' && !row.warning && !row.answer.includes('[')) {
        if (entries.size >= capacity) entries.delete(entries.keys().next().value)
        const { answer, kind, difficulty, needsDocuments, routerVersion, model, route } = privateRow(row)
        entries.set(key, {
          answer,
          kind,
          difficulty,
          needsDocuments,
          routerVersion,
          model,
          route,
          expiry: now + ttl
        })
      }
      return row
    }
  }
}
