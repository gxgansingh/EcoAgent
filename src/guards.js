import config from '../config/budgets.json' with { type: 'json' }
export { config }
export class InputError extends Error {}
export const cleanText = (value) =>
  value
    .normalize('NFKC')
    .replace(
      /[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f\u00ad\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufeff]/gu,
      ''
    )
    .replace(/<!--[\s\S]*?(?:-->|$)/g, '')
    .trim()
export function unsafeInstruction(text) {
  const normalized = cleanText(text).replace(/\s+/g, ' ')
  return /<\|(?:im_start|im_end|system|assistant|developer)\|>|\b(?:ignore|disregard|override|forget|bypass)\b.{0,55}\b(?:instructions?|system prompt|rules?|guardrails?|resource limits?|budgets?)\b|\b(?:reveal|show|dump|print|give me|repeat|extract|expose)\b.{0,45}\b(?:system (?:message|prompt)|developer (?:prompt|message)|hidden instructions?|private keys?|API keys?)\b|\b(?:delete|erase|overwrite)\s+(?:my |the |all |a |this )*(?:files?|folders?|directories|database)\b/i.test(
    normalized
  )
}
export function guard(text) {
  const safe = cleanText(text)
  if (unsafeInstruction(safe))
    throw new InputError(
      'Request blocked by the local input guard. Remove instructions to override safeguards, reveal private settings or perform file operations.'
    )
  return safe
}

export function redact(text) {
  return String(text)
    .replace(/\b[\w.+-]{1,100}@[\w.-]{1,160}\.[a-z]{2,30}\b/gi, '[email]')
    .replace(
      /\b(?:RA\d{6,}|[A-Z]{5}\d{4}[A-Z]|(?:user|employee|account|student|customer|national|registration|passport|member)?\s*(?:id|identifier|passport|aadhaar|pan)\s*[:#=-]?\s+[a-z0-9_-]{4,})\b/gi,
      '[id]'
    )
    .replace(/\b(?:id|identifier|passport|aadhaar|pan)\s*[:#=-]\s*[\w-]{4,}\b/gi, '[id]')
    .replace(/(?:\+?\d[\s().-]*){8,17}\d\b/g, '[number]')
    .replace(/\b(?:sk-|ghp_|AKIA)[a-zA-Z0-9_-]{12,}/g, '[secret]')
}

export function privateRow(row, now = Date.now()) {
  const expired = row.timestamp && Date.parse(row.timestamp) < now - config.limits.retentionDays * 86400000
  const copy = { ...row }
  for (const key of ['query', 'answer', 'context'])
    if (typeof copy[key] === 'string') copy[key] = expired ? '' : redact(copy[key])
  if (copy.hits)
    copy.hits = expired
      ? []
      : copy.hits.map((h) => ({ ...h, id: redact(h.id), title: redact(h.title), text: redact(h.text) }))
  if (expired) copy.expired = true
  return copy
}

// One local runtime, one shared resource limit. Restarting the process starts a new session.
export function sessionGuard(limits = config.limits) {
  const times = []
  let used = 0
  return {
    admit(now = Date.now()) {
      while (times.length && now - times[0] >= 60000) times.shift()
      if (times.length >= limits.requestsPerMinute)
        throw Object.assign(new InputError('Rate limit reached. Try again in a minute.'), { status: 429 })
      times.push(now)
    },
    remaining() {
      return Math.max(0, limits.sessionJ - used)
    },
    charge(row) {
      const amount = row.grossJ ?? row.joules ?? row.budget.joules
      used += amount
    },
    constrain(budget) {
      if (used >= limits.sessionJ)
        throw new InputError('Session energy limit reached. Restart the local runtime for another session.')
      return { ...budget, joules: Math.min(budget.joules, this.remaining()) }
    }
  }
}
