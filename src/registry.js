import { join } from 'node:path'
import { existsSync, readFileSync, writeFileSync } from 'node:fs'
import { root } from './models.js'
import { output, validId, readRows } from './matrix.js'
import { trainModel } from './analysis.js'
import { hash } from './suite.js'
import { InputError } from './guards.js'

const path = join(root, 'storage', 'router.json')
function load(id) {
  if (!id) return { version: 'rules', profile: {}, quality: null }
  if (typeof id !== 'string' || !validId(id) || !existsSync(join(output, id, 'report.json')))
    throw new InputError('Invalid router version.')
  const dir = join(output, id)
  const meta = JSON.parse(readFileSync(join(dir, 'plan.json')))
  const r = JSON.parse(readFileSync(join(dir, 'report.json')))
  const rows = readRows(dir, 'matrix')
  if (meta.id !== id || hash(meta.options) !== hash(r.options) || rows.length !== meta.total)
    throw new InputError('Inconsistent experiment manifest.')
  const router = trainModel(rows, meta.options)
  if (!router.approved || hash(rows) !== r.matrixHash || router.version !== r.router.version)
    throw new InputError('Version did not pass validation and integrity checks.')
  return router
}
export function registry(file = path) {
  let { active = null, previous = null } = existsSync(file) ? JSON.parse(readFileSync(file)) : {}
  let model = load(active)
  return {
    get model() {
      return model
    },
    state() {
      return { active, previous, version: model.version, quality: model.quality }
    },
    switch(id) {
      const next = id === 'rollback' ? previous : id
      if (!next && id !== 'rollback') throw new InputError('Choose a validated version.')
      const candidate = load(next)
      if (next !== active) {
        writeFileSync(file, JSON.stringify({ active: next, previous: active }))
        previous = active
        active = next
        model = candidate
      }
      return this.state()
    }
  }
}
