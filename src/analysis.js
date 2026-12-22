import { choose, learn } from './policy.js'
import { config } from './guards.js'
import { retryAllowed } from './agent.js'
import { summarize } from './benchmark.js'
import { shuffle, hash } from './suite.js'

export const groupsOf = (rows) => [...Map.groupBy(rows, (r) => r.item + '/' + r.pass).values()]

export function fit(groups) {
  const profile = { strata: {}, gains: { small: { n: 0, sum: 0 }, large: { n: 0, sum: 0 } } }
  for (const group of groups) {
    for (const r of group) {
      const kind = r.learningKind
      learn(profile, { ...r, kind }, r.correct)
      // Pool sparse task/route estimates with the model-wide calibration in prediction().
      if (r.route && r.status !== 'rejected') {
        const key = kind + '/' + r.route
        const s = (profile.strata[key] ??= { n: 0, ms: 0, joules: 0, energyN: 0, timeBase: 0, energyBase: 0 })
        const base = r.candidates[0].estimate
        s.n++
        s.timeBase += base.ms
        s.ms += r.ms
        if (r.joules != null) {
          s.energyN++
          s.joules += r.joules
          s.energyBase += base.joules
        }
      }
      // A generation that reached a limit still counts as an incorrect trial.
      if (r.status === 'limited') {
        const s = (profile[kind + '/' + r.route] ??= { wins: 0, trials: 0 })
        s.trials++
      }
    }
    for (const [key, route, base] of [
      ['small', 'compress', 'rag'],
      ['large', 'largeCompress', 'largeRag']
    ]) {
      const compact = group.find((r) => r.policy === route),
        full = group.find((r) => r.policy === base)
      if (
        compact?.saved >= config.compression.minimumSavings &&
        compact.joules != null &&
        full?.joules != null &&
        compact.status === 'completed' &&
        full.status === 'completed'
      ) {
        profile.gains[key].n++
        profile.gains[key].sum += full.joules - compact.joules
      }
    }
  }
  return profile
}
const mean = (values) => (values.length ? values.reduce((a, b) => a + b, 0) / values.length : null)
const usable = (r) => r.status !== 'rejected' && r.joules != null
export function oracle(group) {
  return group.filter(usable).sort((a, b) => Number(b.correct) - Number(a.correct) || a.joules - b.joules)[0]
}
export function stats(rows) {
  if (!rows.length) return null
  const allMeasured = rows.every(usable)
  const joules = allMeasured ? mean(rows.map((r) => r.joules)) : null
  const accuracy = rows.filter((r) => r.correct).length / rows.length
  return {
    n: rows.length,
    accuracy,
    joules,
    joulesPerCorrect: accuracy && joules != null ? joules / accuracy : null
  }
}

// Replays are counterfactual estimates from fixed calls. They never enter
// the measured Pareto frontier. Missing calls invalidate the cost comparison.
export function replay(groups, profile, budget, flags = {}) {
  const results = []
  for (const group of groups) {
    const cs = group.map((r) => r.candidates[0])
    const { selected, candidates } = choose(cs, group[0].learningKind, budget, profile, flags)
    const first = group.find((r) => r.policy === selected?.route)
    if (!first || !usable(first)) {
      results.push({ correct: false, status: 'rejected', joules: null })
      continue
    }
    let result = first
    if (
      !flags.noVerifier &&
      first.model === 'small' &&
      first.status === 'completed' &&
      first.attempts[0].weak
    ) {
      const next = candidates.find(
        (c) =>
          c.model === 'large' &&
          c.rag === selected.rag &&
          c.compressed === selected.compressed &&
          !c.blocked.length
      )
      if (
        retryAllowed(next, first, first.tokens, budget) &&
        budget.maxOutput - first.output >= Math.max(1, next.expected)
      ) {
        const retry = group.find((row) => row.policy === next.route)
        if (
          retry &&
          usable(retry) &&
          retry.tokens + first.tokens <= budget.tokens &&
          retry.output + first.output <= budget.maxOutput
        ) {
          const joules = first.joules + retry.joules
          result = {
            ...retry,
            joules,
            correct:
              retry.correct &&
              joules <= budget.joules &&
              first.ms + retry.ms <= budget.latency &&
              first.carbon + retry.carbon <= budget.carbon
          }
        }
      }
    }
    results.push(result)
  }
  return stats(results)
}
export function gate(baseline, proposed) {
  if (
    !baseline ||
    !proposed ||
    baseline.joules == null ||
    proposed.joules == null ||
    proposed.n !== baseline.n
  )
    return false
  return (
    proposed.accuracy >= baseline.accuracy &&
    (proposed.accuracy > baseline.accuracy || proposed.joules < baseline.joules)
  )
}

export function trainModel(rows, options) {
  const train = groupsOf(rows.filter((r) => r.split === 'train'))
  const validation = groupsOf(rows.filter((r) => r.split === 'validation'))
  const budget = options.budget
  const fitted = fit(train)
  const rules = { gains: fitted.gains }
  const baseline = replay(validation, rules, budget, { noVerifier: !options.verify })
  const thresholds = [
    ...new Set([5, 10, 20, 30, 40, 50, 60, 65, 70, 75, 80, 85, 90, 95, budget.quality])
  ].sort((a, b) => a - b)
  const sweep = thresholds.map((quality) => ({
    quality,
    ...replay(validation, fitted, { ...budget, quality }, { noVerifier: !options.verify })
  }))
  const proposed = sweep
    .filter((s) => s.joules != null)
    .sort(
      (a, b) =>
        b.accuracy - a.accuracy ||
        a.joules - b.joules ||
        Math.abs(a.quality - budget.quality) - Math.abs(b.quality - budget.quality)
    )[0]
  const approved = !!options.calibrate && gate(baseline, proposed)
  const quality = approved ? proposed.quality : budget.quality
  const learningCurve = [0.1, 0.25, 0.5, 0.75, 1].map((fraction) => {
    const n = Math.max(1, Math.round(train.length * fraction))
    const p = fit(train.slice(0, n))
    return { questions: n, ...replay(validation, p, budget, { noVerifier: !options.verify }) }
  })
  const profile = approved ? fitted : rules
  const version = hash({ profile, quality }).slice(0, 16)
  return {
    version,
    profile,
    quality,
    approved,
    baseline,
    proposed,
    sweep,
    learningCurve,
    thresholds,
    decision: !options.calibrate
      ? 'Calibration disabled'
      : approved
        ? 'Validation improved'
        : 'Retained rules after validation'
  }
}

export function analyzeTest(measured, model, options) {
  const { budget, seed } = options
  const groups = groupsOf(measured.filter((r) => r.policy !== 'eco'))
  const oracleRows = groups.map(oracle)
  const agreement = new Map(
    groups.map((group, i) => [group[0].item + '/' + group[0].pass, oracleRows[i]?.policy])
  )
  const random = groups.map((group, i) => shuffle(group, seed + i * 389)[0])
  const adjusted = { ...budget, quality: model.quality }
  const rules = { gains: model.profile.gains }
  const metrics = summarize(measured)
  for (const s of metrics) {
    const set = measured.filter((r) => r.policy === s.policy)
    const times = set.map((r) => r.ms).sort((a, b) => a - b)
    s.medianMs = (times[Math.floor((times.length - 1) / 2)] + times[Math.floor(times.length / 2)]) / 2
    s.joulesPerCorrect = s.accuracy && s.joules != null ? s.joules / s.accuracy : null
    s.routingMs = mean(set.map((r) => r.routingMs))
    s.oracleAgreement = oracleRows.every(Boolean)
      ? set.filter((r) => r.route === agreement.get(r.item + '/' + r.pass)).length / s.n
      : null
    s.retries = set.filter((r) => r.attempts.length > 1).length
    s.belowIdle = set.filter((r) => r.belowIdle).length
    s.grossJ = set.every((r) => r.grossJ != null) ? mean(set.map((r) => r.grossJ)) : null
  }
  const eco = metrics.find((s) => s.policy === 'eco'),
    large = metrics.find((s) => s.policy === 'large')
  const comparable = eco.joules != null && large.joules > 0 && !eco.rejected && !large.rejected
  const savingsPercent = comparable ? 100 * (1 - eco.joules / large.joules) : null
  const accuracyLossPoints = 100 * (large.accuracy - eco.accuracy)
  const target = {
    ...config.target,
    observedSavings: savingsPercent,
    observedLoss: accuracyLossPoints,
    met: comparable
      ? savingsPercent >= config.target.savingsPercent &&
        accuracyLossPoints <= config.target.accuracyLossPoints
      : null
  }
  const variants = {
    reference: {},
    noRetrieval: { noRag: true },
    noCompression: { noCompression: true },
    noVerifier: { noVerifier: true },
    noLearning: {}
  }
  const ablations = Object.fromEntries(
    Object.entries(variants).map(([k, v]) => [
      k,
      replay(groups, k === 'noLearning' ? rules : model.profile, k === 'noLearning' ? budget : adjusted, {
        noVerifier: !options.verify,
        ...v
      })
    ])
  )
  return {
    summary: metrics,
    target,
    replay: {
      random: stats(random),
      oracle: oracleRows.every(Boolean) ? stats(oracleRows) : null,
      rules: replay(groups, rules, budget, { noVerifier: true }),
      ablations,
      sweep: model.thresholds.map((quality) => ({
        quality,
        ...replay(groups, model.profile, { ...budget, quality }, { noVerifier: !options.verify })
      }))
    }
  }
}
