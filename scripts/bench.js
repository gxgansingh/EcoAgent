import { parseArgs } from 'node:util'
import { loadEngine } from '../src/inference.js'
import { loadCorpus } from '../src/retrieval.js'
import { createMeter } from '../src/energy.js'
import { benchmark, configure, folder } from '../src/benchmark.js'

const { values } = parseArgs({
  options: {
    repeats: { type: 'string', default: '3' },
    seed: { type: 'string', default: '42' },
    intensity: { type: 'string', default: '500' },
    'no-learning': { type: 'boolean' }
  }
})
const config = configure({
  repeats: Number(values.repeats),
  seed: Number(values.seed),
  budget: { intensity: Number(values.intensity) },
  calibrate: !values['no-learning']
})
const engine = await loadEngine(console.log)
const meter = createMeter()
try {
  console.log(engine.info, meter.sources, meter.errors)
  const report = await benchmark({ engine, meter, corpus: loadCorpus() }, config, (p) => {
    if (p.current % 25 === 0) console.log(p.phase, p.current, '/', p.total)
  })
  console.table(report.summary)
  console.log('GreenAgentBench', folder, report.id)
} finally {
  meter.close()
  await engine.close()
}
