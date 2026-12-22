import { parseArgs } from 'node:util'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { loadEngine } from '../src/inference.js'
import { loadCorpus } from '../src/retrieval.js'
import { createMeter, measureIdle } from '../src/energy.js'
import { benchmark } from '../src/study.js'
import { output, setup, validId } from '../src/matrix.js'

const { values } = parseArgs({
  options: {
    ...Object.fromEntries(
      ['suite', 'resume', 'size', 'repeats', 'seed', 'intensity', 'max-output', 'quality'].map((k) => [
        k,
        { type: 'string' }
      ])
    ),
    reasoning: { type: 'boolean' },
    'no-learning': { type: 'boolean' },
    'no-verifier': { type: 'boolean' }
  }
})
let config
const id = values.resume
if (id !== undefined) {
  if (!validId(id) || Object.keys(values).length !== 1) throw Error('Pass only --resume and the run ID.')
  config = setup(JSON.parse(readFileSync(join(output, id, 'plan.json'))).options)
} else {
  const budget = {}
  for (const [key, field] of [
    ['intensity', 'intensity'],
    ['quality', 'quality'],
    ['max-output', 'maxOutput']
  ]) {
    if (values[key] !== undefined) budget[field] = Number(values[key])
  }
  config = setup({
    suite: values.suite,
    size: Number(values.size ?? 300),
    repeats: Number(values.repeats ?? 1),
    seed: Number(values.seed ?? 42),
    budget,
    reasoning: values.reasoning,
    calibrate: !values['no-learning'],
    verify: !values['no-verifier']
  })
}
const meter = createMeter()
let engine
try {
  const idle = id ? undefined : await measureIdle(meter)
  engine = await loadEngine(console.log)
  console.log(engine.info, meter.sources, meter.errors)
  const report = await benchmark(
    { engine, meter, corpus: loadCorpus(), idle },
    config,
    (p) => {
      if (p.current % 100 === 0) console.log(p.phase, p.current, '/', p.total)
    },
    undefined,
    id
  )
  console.table(
    report.summary.map(({ policy, accuracy, joules, energySD, short, limited, rejected, frontier }) => ({
      policy,
      accuracy,
      joules,
      energySD,
      short,
      limited,
      rejected,
      frontier
    }))
  )
  console.log('Probe CV', report.repeatability.cv, report.router.decision, report.target)
  console.log('GreenAgentBench', output, report.id)
} finally {
  meter.close()
  await engine?.close()
}
