import { createMeter, checkMeter } from '../src/energy.js'
import { models, installed } from '../src/models.js'
import { cpus } from 'node:os'
const meter = createMeter()
console.log(cpus()[0].model, meter.errors)
console.log('Idle sample', await checkMeter(meter))
meter.close()
for (const model of Object.values(models)) console.log(model.name, installed(model) ? 'present' : 'missing')
