import { DatabaseSync } from 'node:sqlite'
import { mkdirSync } from 'node:fs'
import { join } from 'node:path'
import { root } from './models.js'
import { privateRow } from './guards.js'
import { learn } from './policy.js'

export function historyStore(path = join(root, 'storage', 'lab.sqlite')) {
  mkdirSync(join(root, 'storage'), { recursive: true })
  const db = new DatabaseSync(path)
  db.exec('CREATE TABLE IF NOT EXISTS lab (id TEXT PRIMARY KEY, data TEXT NOT NULL, rating INTEGER)')
  const save = db.prepare('INSERT INTO lab (id,data) VALUES (?,?)')
  const read = db.prepare('SELECT data,rating FROM lab ORDER BY rowid DESC LIMIT ?')
  const rate = db.prepare('UPDATE lab SET rating=? WHERE id=?')
  const update = db.prepare('UPDATE lab SET data=? WHERE id=?')
  let lastSweep = -Infinity
  function clean(now = Date.now()) {
    if (now - lastSweep < 3600000) return
    db.exec('BEGIN')
    try {
      for (const { data } of read.all(-1)) {
        const row = privateRow(JSON.parse(data), now)
        const safe = JSON.stringify(row)
        if (data !== safe) update.run(safe, row.id)
      }
      db.exec('COMMIT')
      lastSweep = now
    } catch (err) {
      db.exec('ROLLBACK')
      throw err
    }
  }
  clean()
  function rows(limit = -1) {
    clean()
    return read
      .all(limit)
      .map((r) => ({ ...privateRow(JSON.parse(r.data)), rating: r.rating == null ? null : !!r.rating }))
  }
  return {
    rows,
    clean,
    add(row) {
      save.run(row.id, JSON.stringify(privateRow(row)))
    },
    rate(id, rating) {
      return rate.run(rating == null ? null : Number(rating), id).changes
    },
    profile(base = {}) {
      const stats = structuredClone(base)
      for (const row of rows())
        if (!row.cached && (row.attempts?.length ?? 1) === 1) learn(stats, row, row.rating)
      return stats
    },
    close() {
      db.close()
    }
  }
}
