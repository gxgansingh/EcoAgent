import { randomUUID } from 'node:crypto'
import { carbonMg } from './energy.js'
import { exceeded, plan, validate } from './policy.js'

export async function infer(runtime, input, options = {}) {
  const { engine, meter, corpus } = runtime
  const request = validate(input)
  const { budget } = request
  const row = { id: randomUUID(), timestamp: new Date().toISOString(), ...request }
  const read = meter.start()
  let measurement, result
  try {
    const { selected, ...analysis } = plan(request, engine, corpus, options.profile, options.exam)
    Object.assign(row, analysis)
    if (selected) {
      const { route, model, tokens, input: count, saved, outputCap, estimate, quality } = selected
      Object.assign(row, { route, model, input: count, saved, outputCap, estimate, quality })
      options.onPlan?.(row)
      let lastCheck = -Infinity
      function stop() {
        if (options.signal?.aborted) return 'cancelled'
        const now = performance.now()
        if (now - lastCheck < 8) return null
        lastCheck = now
        const { ms, cpuJ, gpuJ } = read()
        // A missing channel still gives a lower bound on consumption.
        const joules = (cpuJ ?? 0) + (gpuJ ?? 0)
        return exceeded(budget, { ms, joules, carbon: carbonMg(joules, budget.intensity) })[0] || null
      }
      result = await engine.generate(model, tokens, outputCap, stop, options.onText)
    }
  } finally {
    measurement = read(true)
  }
  const { joules, ms } = measurement
  const carbon = carbonMg(joules, budget.intensity)
  const tokens = result ? row.input + result.output : 0
  const violations = exceeded(budget, { ms, joules, carbon, tokens })
  const status = !result
    ? 'rejected'
    : result.reason === 'cancelled'
      ? 'cancelled'
      : violations.length || result.reason !== 'eos'
        ? 'limited'
        : 'completed'
  return {
    ...row,
    ...measurement,
    carbon,
    tokens,
    violations,
    status,
    answer: result?.answer || '',
    output: result?.output ?? 0,
    reason: result?.reason ?? 'budget',
    verified: joules != null
  }
}
