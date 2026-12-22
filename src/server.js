import http from 'node:http'
import { cpus } from 'node:os'
import { readFileSync, existsSync } from 'node:fs'
import { join } from 'node:path'
import { root, models } from './models.js'
import { loadEngine } from './inference.js'
import { loadCorpus } from './retrieval.js'
import { createMeter, measureIdle } from './energy.js'
import { labCache } from './lab.js'
import { config as settings, privateRow, sessionGuard, redact } from './guards.js'
import { registry } from './registry.js'
import { setup, output } from './matrix.js'
import { readyForPublic } from './suite.js'
import { benchmark, reports } from './study.js'
import { validate, defaults, InputError } from './policy.js'
import { historyStore } from './store.js'
import { dataset, folder, toCSV } from './benchmark.js'

const port = Number(process.env.PORT || 4321)
const store = historyStore(process.env.ECO_LAB_DB || undefined)
setInterval(() => store.clean(), 3600000).unref()
const session = sessionGuard()
const versions = registry(process.env.ECO_ROUTER_FILE || undefined)
const cache = labCache()
const runtime = { meter: createMeter(), corpus: loadCorpus() }
const state = {
  ready: false,
  loading: 'Starting local models',
  cpu: cpus()[0].model,
  models,
  sources: runtime.meter.sources,
  defaults,
  profiles: settings.profiles,
  limits: settings.limits,
  documents: runtime.corpus.length,
  questions: dataset('test').length,
  training: dataset('calibration').length
}
let active = null,
  controller = null
const assets = {
  '/': ['web/index.html', 'text/html'],
  '/app.js': ['web/app.js', 'text/javascript'],
  '/styles.css': ['web/styles.css', 'text/css'],
  '/mark.svg': ['web/mark.svg', 'image/svg+xml'],
  '/manrope.woff2': [
    'node_modules/@fontsource-variable/manrope/files/manrope-latin-wght-normal.woff2',
    'font/woff2'
  ],
  '/plex.woff2': [
    'node_modules/@fontsource/ibm-plex-mono/files/ibm-plex-mono-latin-500-normal.woff2',
    'font/woff2'
  ]
}

async function bodyOf(req) {
  if (!req.headers['content-type']?.startsWith('application/json')) throw new InputError('Expected JSON.')
  let raw = ''
  req.setEncoding('utf8')
  for await (const chunk of req) {
    raw += chunk
    if (raw.length > 100000) throw new InputError('Request too large.')
  }
  try {
    return JSON.parse(raw)
  } catch {
    throw new InputError('Malformed JSON.')
  }
}
async function handle(req, res) {
  const send = (data, code = 200, type = 'application/json') => {
    res.writeHead(code, { 'Content-Type': type + (type.startsWith('text/') ? '; charset=utf-8' : '') })
    res.end(type === 'application/json' ? JSON.stringify(data) : data)
  }
  const allowed = ['127.0.0.1:' + port, 'localhost:' + port]
  res.setHeader(
    'Content-Security-Policy',
    "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'"
  )
  res.setHeader('Cache-Control', 'no-store')
  res.setHeader('X-Content-Type-Options', 'nosniff')
  if (
    !allowed.includes(req.headers.host) ||
    (req.headers.origin && req.headers.origin !== 'http://' + req.headers.host)
  )
    return send({ error: 'Local requests only' }, 403)
  const path = req.url.split('?')[0]
  if (req.method === 'GET') {
    if (Object.hasOwn(assets, path)) {
      const [name, type] = assets[path]
      return send(readFileSync(join(root, name)), 200, type)
    }
    if (/^\/icons\/[a-z0-9-]+\.svg$/.test(path)) {
      const file = join(root, 'node_modules', 'lucide-static', path)
      if (existsSync(file)) return send(readFileSync(file), 200, 'image/svg+xml')
    }
    if (path === '/api/state')
      return send({
        ...state,
        active,
        publicReady: readyForPublic(),
        router: versions.state(),
        remaining: session.remaining()
      })
    if (path === '/api/history') return send(store.rows(200))
    if (path === '/api/history.csv') return send(toCSV(store.rows(), false), 200, 'text/csv')
    if (path === '/api/reports')
      return send(
        reports().map((r) => ({
          ...r,
          repeatSample: r.protocol === 4 && existsSync(join(output, r.id, 'repeat-sample.json'))
        }))
      )
    if (path === '/api/corpus')
      return send(
        runtime.corpus.map((d) => ({ id: redact(d.id), title: redact(d.title), text: redact(d.text) }))
      )
    const match = path.match(
      /^\/export\/(\d{8}T\d{9}Z)\/(GreenAgentBench\.(?:jsonl|csv)|report\.json|(?:calibration|adaptive|matrix)\.jsonl|(?:plan|repeat-sample)\.json)$/
    )
    if (match) {
      const file = join(
        existsSync(join(output, match[1], 'report.json')) ? output : folder,
        match[1],
        match[2]
      )
      if (existsSync(file)) {
        res.setHeader('Content-Disposition', 'attachment; filename="' + match[2] + '"')
        return send(readFileSync(file), 200, 'application/octet-stream')
      }
    }
  }
  if (req.method === 'POST') {
    const body = await bodyOf(req)
    if (!body || typeof body !== 'object' || Array.isArray(body)) throw new InputError('Expected an object.')
    if (path === '/api/rate') {
      if (typeof body?.id !== 'string' || ![true, false, null].includes(body.rating))
        throw new InputError('Invalid rating.')
      cache.clear()
      return send({ ok: store.rate(body.id, body.rating) === 1 })
    }
    if (path === '/api/stop') {
      controller?.abort()
      return send({ ok: true })
    }
    if (!state.ready || active)
      return send({ error: state.error || 'Inference engine busy. Please wait.' }, 409)
    if (path === '/api/router') {
      const data = versions.switch(body.id)
      cache.clear()
      return send(data)
    }
    if (path === '/api/run' || path === '/api/benchmark') {
      const lab = path === '/api/run'
      session.admit()
      const config = lab ? validate(body) : setup(body)
      if (lab) {
        config.budget = session.constrain(config.budget)
        if (versions.model.quality != null && !Object.hasOwn(body.budget ?? {}, 'quality') && !body.preset)
          config.budget.quality = versions.model.quality
      }
      const abort = new AbortController()
      controller = abort
      active = { job: lab ? 'query' : 'benchmark' }
      res.writeHead(200, { 'Content-Type': 'application/x-ndjson' })
      const emit = (type, data) => {
        if (!res.destroyed) res.write(JSON.stringify({ type, data }) + '\n')
      }
      if (lab)
        res.on('close', () => {
          if (!res.writableEnded) abort.abort()
        })
      try {
        if (lab) {
          const row = await cache.run(runtime, config, {
            cache: body.cache === true,
            verify: body.verify !== false,
            profile: store.profile(versions.model.profile),
            version: versions.model.version,
            sessionRemaining: session.remaining(),
            signal: abort.signal,
            onPlan: (plan) => emit('plan', privateRow(plan))
          })
          session.charge(row)
          store.add(row)
          emit('result', { ...privateRow(row), remaining: session.remaining() })
        } else {
          const result = await benchmark(
            runtime,
            config,
            (progress) => {
              active = { job: 'benchmark', ...progress }
              emit('progress', progress)
            },
            abort.signal
          )
          emit('report', result)
        }
      } catch (err) {
        emit('error', abort.signal.aborted ? 'Run stopped.' : err.message)
        if (!abort.signal.aborted) console.error(err)
      } finally {
        active = null
        controller = null
        res.end()
      }
      return
    }
  }
  send({ error: 'Not found' }, 404)
}

const server = http.createServer((req, res) =>
  handle(req, res).catch((err) => {
    const bad = err instanceof InputError
    if (!bad) console.error(err)
    if (!res.headersSent) res.writeHead(bad ? err.status || 400 : 500, { 'Content-Type': 'application/json' })
    res.end(JSON.stringify({ error: bad ? err.message : 'Request failed.' }))
  })
)
server.listen(port, '127.0.0.1', async () => {
  console.log('EcoAgent at http://127.0.0.1:' + port)
  try {
    state.loading = 'Measuring idle power'
    runtime.idle = await measureIdle(runtime.meter)
    const { cpuW, gpuW } = runtime.idle
    state.idle = { cpuW, gpuW }
    runtime.engine = await loadEngine((message) => {
      state.loading = message
      console.log(message)
    })
    state.engine = runtime.engine.info
    state.ready = true
    state.loading = null
    console.log('Ready', state.engine, state.sources)
  } catch (err) {
    state.error = err.message
    console.error(err)
  }
})
