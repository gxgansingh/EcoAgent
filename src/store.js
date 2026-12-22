import { DatabaseSync } from 'node:sqlite'
import { mkdirSync } from 'node:fs'
import { join } from 'node:path'
import { root } from './models.js'
import { learn } from './policy.js'

export function historyStore(path = join(root, 'storage', 'lab.sqlite')) {
  mkdirSync(join(root, 'storage'), { recursive: true })
  const db = new DatabaseSync(path)
  db.exec('CREATE TABLE IF NOT EXISTS lab (id TEXT PRIMARY KEY, data TEXT NOT NULL, rating INTEGER)')
  const save = db.prepare('INSERT INTO lab (id,data) VALUES (?,?)')
  const read = db.prepare('SELECT data,rating FROM lab ORDER BY rowid DESC LIMIT ?')
  const rate = db.prepare('UPDATE lab SET rating=? WHERE id=?')
  function rows(limit = -1) {
    return read
      .all(limit)
      .map((r) => ({ ...JSON.parse(r.data), rating: r.rating == null ? null : !!r.rating }))
  }
  return {
    rows,
    add(row) {
      save.run(row.id, JSON.stringify(row))
    },
    rate(id, rating) {
      return rate.run(rating == null ? null : Number(rating), id).changes
    },
    profile() {
      const stats = {}
      for (const row of rows()) learn(stats, row, row.rating)
      return stats
    },
    close() {
      db.close()
    }
  }
}
