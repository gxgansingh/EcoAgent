import { appendFileSync, mkdirSync, writeFileSync, readFileSync, existsSync } from 'node:fs'
import { join } from 'node:path'
import { cpus, platform, release } from 'node:os'
import { models, root } from './models.js'
import { fixed, settings, InputError } from './policy.js'
import { suiteData, shuffle, hash, evaluate } from './suite.js'
import { score } from './benchmark.js'
import { measureIdle } from './energy.js'

export const output = join(root, 'storage', 'benchmarks', 'v4')
export const validId = (id) => /^\d{8}T\d{9}Z$/.test(id)
export function setup({
  suite = 'local',
  size = 300,
  repeats = 1,
  seed = 42,
  budget,
  calibrate = true,
  verify = true,
  reasoning = false
} = {}) {
  if (
    !['public', 'local'].includes(suite) ||
    !Number.isInteger(size) ||
    size < 5 ||
    size % 5 ||
    size > 300 ||
    !Number.isInteger(repeats) ||
    repeats < 1 ||
    repeats > 5 ||
    !Number.isInteger(seed) ||
    seed < 0 ||
    seed > 4294967295 ||
    typeof reasoning !== 'boolean' ||
    typeof calibrate !== 'boolean' ||
    typeof verify !== 'boolean'
  )
    throw new InputError('Invalid experiment settings.')
  return {
    suite,
    size,
    repeats,
    seed,
    calibrate,
    verify,
    ...(reasoning ? { reasoning } : {}),
    budget: settings({ maxOutput: reasoning ? 192 : 32, ...budget })
  }
}
export const readRows = (dir, name) =>
  readFileSync(join(dir, name + '.jsonl'), 'utf8')
    .trim()
    .split(/\r?\n/)
    .filter(Boolean)
    .map((line) => JSON.parse(line))
export function stabilityStats(rows) {
  const values = rows.map((r) => r.joules)
  if (values.some((v) => v == null) || rows.length < 2)
    return { n: rows.length, mean: null, sd: null, cv: null, pass: false }
  const mean = values.reduce((a, b) => a + b, 0) / values.length
  const sd = Math.sqrt(values.reduce((a, v) => a + (mean - v) ** 2, 0) / (values.length - 1))
  return {
    n: rows.length,
    mean,
    sd,
    cv: mean > 0 ? sd / mean : null,
    pass: rows.length >= 10 && mean > 0 && sd / mean < 0.1
  }
}
export async function stability(runtime, signal) {
  const probes = []
  const prompt = {
    query: 'List the integers 1 through 60 separated by commas.',
    category: 'qa',
    dataset: 'local',
    id: 'meter-repeat'
  }
  for (let i = 0; i < 13; i++) {
    signal?.throwIfAborted()
    const r = await evaluate(runtime, prompt, 'large', settings({ maxOutput: 64 }), { signal })
    if (i >= 3)
      probes.push({
        ms: r.ms,
        joules: r.joules,
        grossJ: r.grossJ,
        cpuJ: r.cpuJ,
        gpuJ: r.gpuJ,
        output: r.output,
        method: r.gpuMethod
      })
  }
  return { ...stabilityStats(probes), probes }
}
export async function collect(runtime, config = {}, progress = () => {}, signal, continuation) {
  const options = setup(config)
  const { suite, size, repeats, seed, budget } = options
  const sets = suiteData(suite, size, seed)
  const started = new Date().toISOString()
  const id = continuation || started.replace(/[-:.]/g, '')
  if (!validId(id)) throw new InputError('Invalid run ID.')
  const dir = join(output, id)
  const planFile = join(dir, 'plan.json')
  const log = join(dir, 'matrix.jsonl')
  const dataHash = hash(sets),
    corpusHash = hash(suite === 'local' ? runtime.corpus : [])
  const hardware = {
    cpu: cpus()[0].model,
    os: platform() + ' ' + release(),
    node: process.version,
    ...runtime.engine.info,
    meters: runtime.meter.sources
  }
  const total = (sets.train.length + sets.validation.length + sets.test.length * repeats) * fixed.length
  let meta,
    rows = []
  if (continuation) {
    meta = JSON.parse(readFileSync(planFile))
    if (
      !meta.formats ||
      existsSync(join(dir, 'report.json')) ||
      hash(options) !== hash(meta.options) ||
      meta.dataHash !== dataHash ||
      meta.corpusHash !== corpusHash ||
      hash(hardware) !== hash(meta.hardware) ||
      hash(models) !== hash(meta.models)
    )
      throw Error('Resume requires the same unfinished configuration and device.')
    rows = readRows(dir, 'matrix')
  } else {
    mkdirSync(dir, { recursive: true })
    progress({ phase: 'Sampling idle power', current: 0, total })
    const idle = runtime.idle ?? (await measureIdle(runtime.meter))
    runtime = { ...runtime, idle }
    const repeatability = await stability(runtime, signal)
    meta = {
      id,
      protocol: 4,
      formats: true,
      started,
      options,
      hardware,
      models,
      idle,
      repeatability,
      corpusHash,
      dataHash,
      total
    }
    writeFileSync(planFile, JSON.stringify(meta, null, 2))
    writeFileSync(log, '', { flag: 'wx' })
  }
  runtime = { ...runtime, idle: meta.idle }
  let position = 0
  for (const split of ['train', 'validation', 'test']) {
    for (let pass = 1; pass <= (split === 'test' ? repeats : 1); pass++) {
      for (const item of shuffle(sets[split], seed + pass)) {
        for (const policy of shuffle(fixed, seed + position + pass)) {
          signal?.throwIfAborted()
          if (position < rows.length) {
            const r = rows[position++]
            if (r.item !== item.id || r.policy !== policy || r.pass !== pass || r.split !== split)
              throw Error('Resume ordering mismatch.')
            continue
          }
          progress({ phase: 'Measuring ' + split, current: position, total, pass, policy, item: item.id })
          const row = await evaluate(runtime, item, policy, budget, { signal, reasoning: options.reasoning })
          signal?.throwIfAborted()
          Object.assign(row, {
            benchmark: id,
            split,
            pass,
            correct: row.status === 'completed' && score(row.answer, item)
          })
          appendFileSync(log, JSON.stringify(row) + '\n')
          rows.push(row)
          position++
        }
      }
    }
  }
  return { dir, meta, rows, sets, runtime }
}
