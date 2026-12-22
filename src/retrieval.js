import { readFileSync, readdirSync, lstatSync } from 'node:fs'
import { join } from 'node:path'
import { root } from './models.js'

import { cleanText, unsafeInstruction } from './guards.js'
const stop = new Set(
  'a an and any are as at be by can do does did for from how i in is it me my of on or please that the this to was were what where when which who why will with would you your give tell only answer many much'.split(
    ' '
  )
)
const words = (text) => (text.toLowerCase().match(/[\p{L}\p{N}]+/gu) || []).filter((t) => !stop.has(t))

export function loadCorpus(dir = join(root, 'knowledge')) {
  return readdirSync(dir)
    .filter((name) => /\.(md|txt)$/i.test(name))
    .sort()
    .flatMap((file) => {
      const stat = lstatSync(join(dir, file))
      if (!stat.isFile() || stat.size > 1024 * 1024 || unsafeInstruction(file)) return []
      const [heading, ...body] = readFileSync(join(dir, file), 'utf8').trim().split(/\r?\n/)
      const title = heading.startsWith('# ') ? heading.slice(2) : file
      const content = title === file ? [heading, ...body].join('\n') : body.join('\n')
      return content
        .trim()
        .split(/\r?\n\s*\r?\n/)
        .filter(Boolean)
        .flatMap((p) => p.match(/[\s\S]{1,1100}(?:\s|$)|[\s\S]{1,1100}/g) || [])
        .map((text, i) => ({ id: file + '#' + (i + 1), title: cleanText(title), text: cleanText(text) }))
        .filter((d) => d.text && !unsafeInstruction(d.title + ' ' + d.text))
    })
}

// Okapi BM25. A hit must match actual terms, never an empty default vector.
export function rank(query, docs) {
  if (!docs.length) return []
  const terms = [...new Set(words(query))]
  const bags = docs.map((doc) => words((doc.title || '') + ' ' + doc.text))
  const avg = bags.reduce((sum, bag) => sum + bag.length, 0) / docs.length || 1
  const idf = new Map(
    terms.map((t) => {
      const df = bags.filter((b) => b.includes(t)).length
      return [t, Math.log(1 + (docs.length - df + 0.5) / (df + 0.5))]
    })
  )
  return docs
    .map((doc, i) => {
      let score = 0,
        matches = 0
      for (const t of terms) {
        const tf = bags[i].filter((w) => w === t).length
        if (!tf) continue
        matches++
        score += (idf.get(t) * tf * 2.2) / (tf + 1.2 * (0.25 + (0.75 * bags[i].length) / avg))
      }
      return { ...doc, score, coverage: matches / (terms.length || 1), matches }
    })
    .sort((a, b) => b.score - a.score)
}

export function retrieve(query, docs) {
  const sorted = rank(
    query,
    docs.filter((d) => !unsafeInstruction((d.title || '') + ' ' + d.text))
  )
  return sorted
    .filter(
      (d) => d.matches && d.coverage >= (docs[0]?.external ? 0.12 : 0.5) && d.score >= sorted[0].score * 0.55
    )
    .slice(0, 2)
}

export function compress(query, text) {
  const parts = [
    ...new Set(
      text
        .trim()
        .split(/(?<=[.!?])\s+|\n+/)
        .map((s) => s.trim())
        .filter(Boolean)
    )
  ]
  if (parts.length < 3) return parts.join('\n')
  const ranked = rank(
    query,
    parts.map((text, i) => ({ text, i }))
  )
  const selected = ranked.slice(0, Math.max(2, Math.ceil(parts.length * 0.35)))
  return selected
    .sort((a, b) => a.i - b.i)
    .map((s) => s.text)
    .join('\n')
}
