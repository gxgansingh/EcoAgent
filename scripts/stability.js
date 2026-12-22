import { loadEngine } from '../src/inference.js'
import { createMeter, measureIdle } from '../src/energy.js'
import { stability } from '../src/matrix.js'
let engine
const meter = createMeter()
try {
  const idle = await measureIdle(meter)
  engine = await loadEngine(console.log)
  console.log('Idle W', idle.cpuW, idle.gpuW)
  const result = await stability({ engine, meter, idle, corpus: [] })
  console.table(result.probes)
  console.log('Coefficient of variation', result.cv, 'Below 10%', result.pass)
} finally {
  meter.close()
  await engine?.close()
}
