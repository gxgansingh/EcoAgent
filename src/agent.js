import { randomUUID } from 'node:crypto'
import { carbonMg, subtractIdle } from './energy.js'
import { exceeded, plan, validate } from './policy.js'
import { cleanText, redact } from './guards.js'

export function verifyAnswer(answer, kind, numeric = false) {
  const text = answer.trim()
  if (
    !text ||
    /\b(?:not sure|cannot determine|do not know|don't know|insufficient (?:information|context)|unable to answer|cannot answer)\b/i.test(
      text
    )
  )
    return 'Uncertain or empty answer'
  if (kind === 'choice' && !/^\(?[A-D](?:[.)][^\n]*)?$/i.test(text)) return 'Unexpected choice format'
  if (numeric && !/\d/.test(text)) return 'Numeric answer missing'
  if (/(.{12,60})\1\1/u.test(text)) return 'Repeated text'
  return null
}
export function retryAllowed(candidate, usage, spent, budget) {
  if (!candidate || usage.joules == null) return false
  const energy = usage.joules + candidate.estimate.joules
  return !exceeded(budget, {
    tokens: spent + candidate.input + Math.max(candidate.expected, 1),
    ms: usage.ms + candidate.estimate.ms,
    joules: energy,
    carbon: carbonMg(energy, budget.intensity)
  }).length
}

export async function infer(runtime, input, options = {}) {
  const { engine, meter, corpus, idle } = runtime
  const read = meter.start()
  const started = performance.now()
  let row, measurement, result, request
  let inputTokens = 0,
    outputTokens = 0
  const attempts = []
  try {
    request = validate(input)
    const { budget } = request
    row = {
      id: randomUUID(),
      timestamp: new Date().toISOString(),
      ...request,
      attempts,
      routerVersion: options.version ?? 'local'
    }
    const { selected, retry, ...analysis } = plan(
      request,
      engine,
      corpus,
      options.profile,
      options.exam,
      options
    )
    Object.assign(row, analysis, { routingMs: performance.now() - started })
    let lastCheck = -Infinity
    function usage() {
      return subtractIdle(read(), idle)
    }
    function stop() {
      if (options.signal?.aborted) return 'cancelled'
      const now = performance.now()
      if (now - lastCheck < 8) return null
      lastCheck = now
      const m = usage()
      const joules = m.joules ?? (m.cpuJ ?? 0) + (m.gpuJ ?? 0)
      if (m.grossJ != null && m.grossJ > options.sessionRemaining) return 'session'
      return exceeded(budget, { ms: m.ms, joules, carbon: carbonMg(joules, budget.intensity) })[0] || null
    }
    async function run(c) {
      const { route, model, tokens, input, saved, estimate, quality } = c
      const outputCap = Math.min(
        c.outputCap,
        budget.tokens - inputTokens - outputTokens - input,
        budget.maxOutput - outputTokens
      )
      Object.assign(row, { route, model, input, saved, estimate, quality, outputCap })
      options.onPlan?.(row)
      lastCheck = -Infinity
      const response = await engine.generate(model, tokens, outputCap, stop, options.onText, options.format)
      inputTokens += input
      outputTokens += response.output
      const answer = cleanText(response.answer)
      const weak = verifyAnswer(
        answer,
        row.kind,
        options.numeric ?? (row.kind === 'reasoning' && /\d/.test(request.query))
      )
      attempts.push({ route, model, input, output: response.output, reason: response.reason, weak })
      return { ...response, answer, weak }
    }
    if (selected) {
      result = await run(selected)
      if (
        result.weak &&
        result.reason === 'eos' &&
        retry &&
        options.verify !== false &&
        !options.signal?.aborted
      ) {
        const spent = usage()
        if (
          retryAllowed(retry, spent, inputTokens + outputTokens, budget) &&
          budget.maxOutput - outputTokens >= Math.max(1, retry.expected)
        ) {
          row.escalation = result.weak
          row.why += ' Verification triggered one larger-model retry.'
          result = await run(retry)
        } else row.warning = 'Weak answer. The remaining verified budget does not cover a retry.'
      }
      if (result.weak) row.warning ??= result.weak + '. Check the response before using it.'
      if (!row.hits.length && !request.context && (row.needsDocuments || selected.rag))
        row.warning ??= 'No supporting passage matched the question.'
      if (!options.exam) result.answer = redact(result.answer)
    }
  } finally {
    measurement = subtractIdle(read(true), idle)
  }
  const { budget } = request
  const { joules, ms } = measurement
  const carbon = carbonMg(joules, budget.intensity)
  const tokens = inputTokens + outputTokens
  const violations = exceeded(budget, { ms, joules, carbon, tokens })
  const status = !result
    ? 'rejected'
    : result.reason === 'cancelled'
      ? 'cancelled'
      : violations.length || result.reason !== 'eos'
        ? 'limited'
        : 'completed'
  const large = row.candidates.find((c) => c.route === 'large')
  const savings =
    large && selectedEnergy(row) != null ? 100 * (1 - selectedEnergy(row) / large.estimate.joules) : null
  return {
    ...row,
    ...measurement,
    carbon,
    carbonUnit: 'mg CO2',
    tokens,
    input: inputTokens,
    output: outputTokens,
    violations,
    status,
    answer: result?.answer || '',
    reason: result?.reason ?? 'budget',
    verified: joules != null,
    estimatedSavingPct: savings
  }
}
function selectedEnergy(row) {
  if (!row.attempts.length) return null
  return row.attempts.reduce(
    (sum, a) => sum + row.candidates.find((c) => c.route === a.route).estimate.joules,
    0
  )
}
