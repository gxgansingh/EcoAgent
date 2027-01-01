const $ = (id) => document.getElementById(id)
const esc = (value) =>
  String(value ?? '').replace(
    /[&<>"']/g,
    (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]
  )
const icon = (name) => '<i data-i="' + name + '" aria-hidden="true"></i>'
function icons(root = document) {
  root
    .querySelectorAll('i[data-i]')
    .forEach((el) => el.style.setProperty('--icon', 'url("/icons/' + el.dataset.i + '.svg")'))
}
function html(id, content) {
  $(id).innerHTML = content
  icons($(id))
}
const format = (v, dp = 1) => (v == null ? '—' : v.toLocaleString('en-US', { maximumFractionDigits: dp }))
const date = (v) =>
  new Date(v).toLocaleString('en-GB', {
    month: 'short',
    day: 'numeric',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit'
  })
const percent = (v) => format(v * 100) + '%'
const policies = {
  eco: ['EcoAgent', 'Adaptive', 'leaf', '#087857', '#a7f7ac'],
  small: ['Small LLM', 'Qwen3 · 0.6B', 'box', '#188061', '#8aefbe'],
  large: ['Large LLM', 'Qwen3 · 4B', 'boxes', '#805bd2', '#c4a4ff'],
  rag: ['Retrieval', '0.6B + RAG', 'database', '#317ebd', '#85cbff'],
  compress: ['Compression', '0.6B compact', 'shrink', '#bb791d', '#f9c579'],
  largeRag: ['4B + RAG', '4B + RAG', 'database', '#205481', '#85cbff'],
  largeCompress: ['4B + compression', '4B compact', 'shrink', '#a34749', '#f9c579']
}
const name = (k) => policies[k]?.[0] ?? 'No route'
const types = {
  qa: 'Factual QA',
  reasoning: 'Reasoning',
  choice: 'Multiple choice',
  knowledge: 'Knowledge base',
  document: 'Document QA'
}
const fields = [
  ['tokens', 'Token limit', 'tokens', 'layers', 1, 4096, '#178263'],
  ['joules', 'Energy', 'J', 'zap', 0, 600, '#c38318'],
  ['carbon', 'Carbon', 'mg CO₂', 'leaf', 0, 120, '#479d50'],
  ['latency', 'Latency', 'ms', 'timer', 1, 15000, '#7864c7']
]
const samples = [
  ['Quick fact', 'lightbulb', 'What is the capital of Japan?'],
  [
    'Reasoning',
    'brain',
    'A lab has 12 solar panels that each produce 350 watts. If 2 panels stop working, what is the total output in kilowatts?'
  ],
  ['Local RAG', 'database', 'How many panels does the Kestrel solar array have?'],
  [
    'Compression',
    'shrink',
    'Which hall hosted the design showcase?',
    'The annual design festival opened on Monday. More than 200 visitors attended the launch event. A local band performed in the courtyard at noon. The design showcase was hosted in Harbor Hall. Volunteers gave out reusable water bottles. A workshop on sustainable materials followed. Exhibitors submitted their portfolios online. The closing discussion took place in Summit Hall on Friday.'
  ]
]
let state = {},
  budget = {},
  verify = true,
  cache = false,
  context = '',
  busy = '',
  reportList = [],
  history = [],
  toastTimer
async function get(path, body) {
  const res = await fetch(
    '/api/' + path,
    body
      ? { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) }
      : {}
  )
  if (!res.ok) throw Error((await res.json()).error)
  return res.json()
}
async function stream(path, body, receive) {
  const res = await fetch('/api/' + path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body)
  })
  if (!res.ok) throw Error((await res.json()).error)
  let buffer = ''
  for await (const chunk of res.body.pipeThrough(new TextDecoderStream())) {
    const parts = (buffer + chunk).split('\n')
    buffer = parts.pop()
    for (const line of parts) {
      const { type, data } = JSON.parse(line)
      if (type === 'error') throw Error(data)
      receive(type, data)
    }
  }
}
function toast(message) {
  $('toast').textContent = message
  $('toast').hidden = false
  clearTimeout(toastTimer)
  toastTimer = setTimeout(() => ($('toast').hidden = true), 4400)
}
function modal(title, body, save, label = 'Save changes') {
  $('modalTitle').textContent = title
  html('modalBody', body + (save ? '<button class="primary" id="save">' + label + '</button>' : ''))
  if (save)
    $('save').onclick = () => {
      if (save() !== false) $('modal').close()
    }
  $('modal').showModal()
}
$('close').onclick = () => $('modal').close()
$('modal').onclick = (e) => {
  if (e.target === $('modal') && e.clientX < $('modal').getBoundingClientRect().left) $('modal').close()
}
function showMap(route, phase = 'Standby') {
  const routes = ['small', 'large', 'rag', 'compress']
  const actual = route
  route = { largeRag: 'rag', largeCompress: 'compress' }[actual] || actual
  $('network').classList.toggle('picked', !!route)
  $('phase').classList.toggle('live', !!route)
  html('phase', '<b></b>' + esc(phase))
  html(
    'routes',
    routes
      .map((k) => {
        const [label, sub, symbol, , tone] = policies[k]
        return (
          '<div class="node ' +
          (k === route ? 'focus' : '') +
          '" style="--tone:' +
          tone +
          '"><span class="symbol">' +
          icon(symbol) +
          '</span><div><b>' +
          label +
          '</b><small>' +
          (k === route ? policies[actual][1] : sub) +
          '</small></div></div>'
        )
      })
      .join('')
  )
  html(
    'wires',
    routes
      .map((k, i) => {
        const color = policies[k][4],
          end = 37.5 + 75 * i
        const path = 'M 127 150 C 211 150, 181 ' + end + ', 280 ' + end
        const active = !route || k === route
        return (
          '<g fill="none" stroke="' +
          color +
          '" opacity="' +
          (active ? 1 : 0.15) +
          '"><path d="' +
          path +
          '" stroke-width="' +
          (k === route ? 2.5 : 1.35) +
          '" opacity=".7"/>' +
          (active
            ? '<path class="flow" style="color:' +
              color +
              ';animation-delay:-' +
              i * 1.3 +
              's" d="' +
              path +
              '" stroke-width="3"/>'
            : '') +
          '</g>'
        )
      })
      .join('')
  )
}
function controls() {
  html(
    'controls',
    fields
      .map(
        ([k, label, unit, symbol, min, max, tone]) =>
          '<div class="control" style="--tone:' +
          tone +
          '"><label class="metric-label" for="n-' +
          k +
          '"><span class="metric-symbol">' +
          icon(symbol) +
          '</span>' +
          label +
          '</label>' +
          '<div class="setting"><input type="number" min="' +
          min +
          '" max="' +
          max +
          '" step="1" id="n-' +
          k +
          '"><span>' +
          unit +
          '</span></div>' +
          '<input aria-label="' +
          label +
          '" type="range" min="' +
          min +
          '" max="' +
          max +
          '" id="r-' +
          k +
          '"></div>'
      )
      .join('')
  )
  for (const [k, , , symbol, min, max] of fields) {
    const n = $('n-' + k),
      r = $('r-' + k)
    function set(v) {
      budget[k] = Math.round(Math.min(max, Math.max(min, v)))
      n.value = r.value = budget[k]
      n.style.width = n.value.length + 0.25 + 'ch'
      r.style.setProperty('--pc', ((+r.value - min) / (max - min)) * 100 + '%')
    }
    r.oninput = () => set(+r.value)
    n.oninput = () => {
      n.style.width = Math.max(1, n.value.length) + 0.25 + 'ch'
    }
    n.onchange = () => set(n.value === '' ? budget[k] : +n.value)
    n.onfocus = () => n.select()
    set(budget[k])
  }
}
const field = (k, title, v, min, max) =>
  '<label class="field">' +
  title +
  '<input id="f-' +
  k +
  '" type="number" value="' +
  v +
  '" min="' +
  min +
  '" max="' +
  max +
  '" required></label>'
const check = (id, title, value) =>
  '<label class="field">' +
  title +
  '<input type="checkbox" id="' +
  id +
  '" ' +
  (value ? 'checked' : '') +
  '></label>'
function validateModal() {
  return [...$('modalBody').querySelectorAll('input')].every((el) => el.reportValidity())
}
$('advanced').onclick = () =>
  modal(
    'Advanced settings',
    '<p>The router favors cheaper routes as you lower the quality target. Grid intensity sets the estimated CO₂ per kWh.</p>' +
      field('quality', 'Quality target (%)', budget.quality, 0, 100) +
      field('maxOutput', 'Maximum output tokens', budget.maxOutput, 1, 512) +
      field('intensity', 'Grid intensity (g CO₂/kWh)', budget.intensity, 0, 3000) +
      check('verify', 'Retry weak answers once if affordable', verify) +
      check('cache', 'Reuse matching answers for five minutes', cache),
    () => {
      if (!validateModal()) return false
      for (const k of ['quality', 'maxOutput', 'intensity']) budget[k] = +$('f-' + k).value
      verify = $('verify').checked
      cache = $('cache').checked
      toast('Advanced settings updated.')
    }
  )
$('preset').onchange = () => {
  budget = { ...state.profiles[$('preset').value] }
  controls()
}
$('reset').onclick = () => {
  $('preset').value = 'Balanced'
  verify = true
  cache = false
  budget = { ...state.defaults }
  controls()
  toast('All budgets and advanced settings reset.')
}
function setContext(value) {
  context = value.trim()
  $('addContext').querySelector('span').textContent = context
    ? 'Context · ' + format(context.length) + ' chars'
    : 'Add context'
}
$('addContext').onclick = () =>
  modal(
    'Reference context',
    '<p>Paste a passage to answer questions about it. Compression ranks its sentences by relevance. Clear the field to remove the passage.</p><textarea id="context" rows="10" maxlength="18000" placeholder="Paste reference text here…">' +
      esc(context) +
      '</textarea>',
    () => setContext($('context').value),
    'Apply context'
  )
$('corpus').onclick = async () => {
  const docs = await get('corpus')
  modal(
    'Knowledge base',
    '<p>FAISS and keyword retrieval search ' +
      docs.length +
      ' passages. The included records are fictional examples. Add .md or .txt files in the knowledge folder and restart to include your own material.</p>' +
      [...new Set(docs.map((d) => d.title))]
        .map(
          (t) =>
            '<details><summary>' +
            esc(t) +
            '</summary>' +
            docs
              .filter((d) => d.title === t)
              .map((d) => '<p>' + esc(d.text) + '</p>')
              .join('') +
            '</details>'
        )
        .join('')
  )
}
$('about').onclick = () =>
  modal(
    'How routing works',
    '<h3>1. Analyze the question</h3><p>EcoAgent checks the request for reasoning steps, comparisons, choices and supporting material.</p>' +
    '<h3>2. Choose a model</h3><p>Protocol 8 can start short lookups and simple calculations on 0.6B. Complex tasks follow the validated task defaults. Limits on tokens, energy, carbon and time apply throughout. You can activate a validated profile in Benchmarks.</p>' +
    '<h3>3. Verify the answer</h3><p>The router checks a short extraction against its source and confidence cutoff. If a check fails, the router can retry once on 4B when the remaining budget allows. Both calls count toward the same request.</p>' +
    '<h3>4. Read the measurements</h3><p>CPU and GPU readings include other device activity. A token can cross a limit between checks. Completed requests inform cost estimates, and ratings inform quality estimates. Lab feedback stays separate from benchmark calibration.</p>'
  )
$('runtime').onclick = () =>
  modal(
    'Local runtime',
    '<p>' +
      esc(state.error || state.loading || 'Models loaded and ready for local inference.') +
      '</p>' +
      [
        ['Router version', state.router?.version],
        ['Session remaining', format(state.remaining, 0) + ' J'],
        ['Idle CPU / GPU', format(state.idle?.cpuW, 2) + ' W / ' + format(state.idle?.gpuW, 2) + ' W'],
        ['Backend', state.engine?.backend],
        ['GPU', state.engine?.devices.join(', ')],
        ['CPU', state.cpu],
        ['CPU meter', state.sources?.cpu],
        ['GPU meter', state.sources?.gpu],
        ['Small model', state.models?.small.name],
        ['Large model', state.models?.large.name]
      ]
        .map(([k, v]) => '<div class="kv"><span>' + k + '</span><b>' + esc(v || 'Unavailable') + '</b></div>')
        .join('') +
      '<p>Missing channels are left blank. A combined energy or carbon value requires both meters.</p>'
  )
function count() {
  $('count').textContent = format($('query').value.length) + ' / 6,000'
}
$('query').oninput = count
html(
  'examples',
  samples
    .map(
      ([label, symbol], i) =>
        '<button data-sample="' +
        i +
        '" style="--accent:' +
        Object.values(policies)[i + 1][3] +
        '">' +
        icon(symbol) +
        label +
        '</button>'
    )
    .join('')
)
$('examples').onclick = (e) => {
  const btn = e.target.closest('button')
  if (!btn || busy) return
  const [, , query, body = ''] = samples[btn.dataset.sample]
  $('policy').value = btn.dataset.sample === '3' ? 'compress' : 'eco'
  $('query').value = query
  setContext(body)
  count()
  $('query').focus()
  $('result').hidden = true
  showMap()
}
function refreshControls() {
  refreshCodexControls()
  const running = busy === 'query'
  $('runtimeLabel').textContent = state.error
    ? 'Setup required'
    : !state.ready
      ? 'Loading models'
      : busy
        ? 'Running'
        : 'Local models'
  $('runtime').classList.toggle('online', !!state.ready)
  $('run').disabled = !state.ready || (busy && !running)
  $('run').classList.toggle('stop', running)
  html('run', running ? icon('square') + 'Stop generation' : icon('play') + 'Run inference <kbd>Ctrl ↵</kbd>')
  $('newBench').disabled = !!busy || !state.ready
  document
    .querySelectorAll('#lab input,#lab select,#query,#addContext,#advanced,#reset')
    .forEach((el) => (el.disabled = running))
}
function metrics(items) {
  return (
    '<div class="metrics">' +
    items.map(([k, v]) => '<div><small>' + esc(k) + '</small><b>' + esc(v) + '</b></div>').join('') +
    '</div>'
  )
}
function wrapTable(head, rows) {
  return (
    '<div class="scroll"><table><thead><tr>' +
    head.map((h) => '<th>' + h + '</th>').join('') +
    '</tr></thead><tbody>' +
    rows.join('') +
    '</tbody></table></div>'
  )
}
const tr = (values, attrs = '') =>
  '<tr ' + attrs + '>' + values.map((v) => '<td>' + v + '</td>').join('') + '</tr>'
function renderResult(r) {
  const status =
    r.status === 'completed'
      ? 'Completed'
      : r.status === 'limited'
        ? 'Limit reached'
        : r.status === 'cancelled'
          ? 'Stopped'
          : 'Rejected'
  if (r.remaining != null) state.remaining = r.remaining
  showMap(r.route, r.cached ? 'Cached' : status)
  const warning =
    r.status === 'limited'
      ? 'Generation reached a limit. ' +
        (r.violations.length ? 'Exceeded ' + r.violations.join(', ') : 'Stopped at ' + r.reason + ' limit.')
      : r.status === 'rejected'
        ? 'No route fits. Increase the budgets or shorten the context.'
        : ''
  const buttons =
    r.status === 'completed' && !r.cached && (r.attempts?.length ?? 1) === 1
      ? '<button class="icon" aria-label="Correct" title="Mark correct" id="up">' +
        icon('thumbs-up') +
        '</button><button class="icon" aria-label="Incorrect" title="Mark incorrect" id="down">' +
        icon('thumbs-down') +
        '</button>'
      : ''
  html(
    'result',
    '<article><div class="between"><h2>' +
      icon('message-square') +
      'Response</h2><div class="line">' +
      buttons +
      (r.answer
        ? '<button class="icon" id="copy" aria-label="Copy response" title="Copy">' +
          icon('copy') +
          '</button>'
        : '') +
      '</div></div>' +
      '<div class="tags"><b>' +
      name(r.route) +
      '</b> · ' +
      (r.model && !r.cached ? (r.model === 'small' ? '0.6B' : '4B') + ' · ' : '') +
      types[r.kind] +
      ' · ' +
      (r.cached ? 'Cached' : status) +
      (r.attempts?.length > 1 ? ' · 1 retry' : '') +
      '</div>' +
      (r.fallback ? '<p class="warn">' + esc(r.why) + '</p>' : '') +
      (r.warning ? '<p class="warn">' + esc(r.warning) + '</p>' : '') +
      (warning ? '<p class="warn">' + esc(warning) + '</p>' : '') +
      '<div class="answer">' +
      esc(r.answer) +
      '</div>' +
      metrics([
        ['Tokens', r.tokens],
        [r.accounting === 'net' ? 'Net energy' : 'Energy', format(r.joules, 2) + ' J'],
        ['Carbon', format(r.carbon, 3) + ' mg'],
        ['Latency', format(r.ms) + ' ms']
      ]) +
      '<p class="note">' +
      (r.verified
        ? 'CPU ' +
          format(r.cpuJ, 2) +
          ' J · GPU ' +
          format(r.gpuJ, 2) +
          ' J · ' +
          r.gpuSamples +
          ' GPU samples · ' +
          r.budget.intensity +
          (r.carbonUnit ? ' g CO₂/kWh' : ' g CO₂e/kWh')
        : 'Incomplete telemetry. Combined energy and carbon are unavailable.') +
      (r.accounting === 'net' ? ' · Gross ' + format(r.grossJ, 2) + ' J' : '') +
      (r.belowIdle ? ' · A channel fell below idle.' : '') +
      (r.shortWindow ? ' · Short window, higher uncertainty.' : '') +
      '</p>' +
      (r.attempts?.length > 1
        ? '<p class="note">Attempts · ' +
          r.attempts.map((a) => name(a.route) + ' (' + (a.input + a.output) + ' tokens)').join(' → ') +
          (r.escalation ? '. ' + esc(r.escalation) + '.' : '') +
          '</p>'
        : '') +
      (r.estimatedSavingPct != null
        ? '<p class="note">Forecast vs. large model · ' +
          format(Math.abs(r.estimatedSavingPct)) +
          '% ' +
          (r.estimatedSavingPct >= 0 ? 'less' : 'more') +
          ' energy · ' +
          format(r.routingMs, 2) +
          ' ms routing time</p>'
        : '') +
      '<details><summary>Routing decision</summary><p>' +
      esc(r.why) +
      (r.difficulty ? ' Difficulty · ' + esc(r.difficulty) + '.' : '') +
      ' Input ' +
      (r.input ?? 0) +
      ' tokens, output ' +
      r.output +
      ' tokens.' +
      (r.saved > 0 ? ' Compression removed ' + r.saved + ' input tokens.' : '') +
      '</p>' +
      (r.attempts?.[0]?.confidence != null
        ? '<p class="note">0.6B token confidence · ' + percent(r.attempts[0].confidence) +
          (r.attempts[0].fact ? '' : r.attempts[0].grounded ? ' · Source span found' : ' · No independent source span') + '</p>'
        : '') +
      (r.cached
        ? ''
        : wrapTable(
            ['Route', 'Quality¹', 'Input', 'Est. J', 'Est. mg', 'Est. ms', 'Decision'],
            r.candidates.map((c) =>
              tr([
                name(c.route),
                percent(c.quality),
                c.input,
                format(c.estimate.joules, 2),
                format(c.estimate.carbon, 2),
                format(c.estimate.ms),
                c.blocked.join(', ') || (c.route === r.route ? 'Selected' : 'Eligible')
              ])
            )
          ) +
          '<p class="note">¹ Quality estimates use the active router and available feedback. Actual accuracy varies.</p>') +
      '</details>' +
      r.hits
        .map(
          (d) =>
            '<details><summary>' +
            esc(d.title) +
            ' · ' +
            esc(d.id) +
            '</summary><p>' +
            esc(d.text) +
            '</p></details>'
        )
        .join('') +
      '</article>'
  )
  if ($('copy'))
    $('copy').onclick = async () => {
      await navigator.clipboard.writeText(r.answer)
      toast('Response copied.')
    }
  function ratings() {
    for (const [key, v] of [
      ['up', true],
      ['down', false]
    ])
      if ($(key)) {
        $(key).classList.toggle('active', r.rating === v)
        $(key).onclick = async () => {
          const rating = r.rating === v ? null : v
          await get('rate', { id: r.id, rating })
          r.rating = rating
          ratings()
          toast('Feedback updated for future queries.')
        }
      }
  }
  ratings()
}
$('run').onclick = async () => {
  if (busy) return get('stop', {})
  if (!$('query').value.trim()) {
    $('query').focus()
    return toast('Enter a prompt or choose an example.')
  }
  busy = 'query'
  refreshControls()
  $('result').hidden = false
  html(
    'result',
    '<article><h2>' +
      icon('message-square') +
      'Generating response…</h2><div id="stream" class="answer"></div></article>'
  )
  showMap(null, 'Analyzing')
  try {
    await stream(
      'run',
      {
        query: $('query').value,
        context,
        budget,
        preset: $('preset').value,
        verify,
        cache,
        policy: $('policy').value
      },
      (type, data) => {
        if (type === 'plan') showMap(data.route, 'Running')
        if (type === 'text') $('stream').textContent = data
        if (type === 'result') renderResult(data)
      }
    )
    if (location.hash === '#history') await loadHistory()
    if (!$('lab').hidden && $('result').getBoundingClientRect().bottom > innerHeight)
      $('result').scrollIntoView({ behavior: 'smooth', block: 'nearest' })
  } catch (err) {
    toast(err.message)
    $('result').hidden = true
    showMap()
  } finally {
    busy = ''
    refreshControls()
  }
}
$('query').onkeydown = (e) => {
  if ((e.ctrlKey || e.metaKey) && e.key === 'Enter') {
    e.preventDefault()
    $('run').click()
  }
}

function badge(k) {
  return '<span class="badge" style="--tone:' + policies[k][3] + '">' + name(k) + '</span>'
}
function plot(summary) {
  const points = summary.filter((s) => s.joules != null && s.rejected === 0)
  if (!points.length)
    return '<p>No complete policies have both energy readings. Review the meter status or adjust budgets.</p>'
  const max = Math.max(1, Math.ceil((Math.max(...points.map((p) => p.joules)) * 1.1) / 5) * 5)
  const top = Math.min(100, Math.max(10, Math.ceil(Math.max(...points.map((p) => p.accuracy)) * 11) * 10))
  const x = (p) => 54 + (535 * p.joules) / max,
    y = (p) => 276 - (240 * p.accuracy * 100) / top
  let parts = ''
  for (let i = 0; i <= 5; i++) {
    const cy = 276 - i * 48,
      cx = 54 + 107 * i
    parts +=
      '<path stroke="#e0e8e4" d="M54 ' +
      cy +
      'H589"/><text x="44" y="' +
      (cy + 4) +
      '" text-anchor="end">' +
      (i * top) / 5 +
      '%</text>' +
      '<text x="' +
      cx +
      '" y="300" text-anchor="middle">' +
      format((i * max) / 5, 2) +
      '</text>'
  }
  const front = points.filter((s) => s.frontier).sort((a, b) => a.joules - b.joules)
  parts +=
    '<polyline points="' +
    front.map((p) => x(p) + ',' + y(p)).join(' ') +
    '" stroke="#17805b" stroke-dasharray="6 5" fill="none" stroke-width="2"/>'
  for (const p of points.sort((a, b) => Number(a.frontier) - Number(b.frontier))) {
    const color = policies[p.policy][3]
    parts +=
      '<g><title>' +
      name(p.policy) +
      ' · ' +
      percent(p.accuracy) +
      ' · ' +
      format(p.joules, 2) +
      ' J</title><circle cx="' +
      x(p) +
      '" cy="' +
      y(p) +
      '" r="' +
      (p.frontier ? 8 : 6) +
      '" fill="' +
      color +
      '" stroke="white" stroke-width="2"/>' +
      '</g>'
  }
  return (
    '<svg class="plot" viewBox="0 0 625 340" role="img" aria-label="Exact match accuracy versus average joules per query. Values appear in the table."><text x="54" y="15">Exact match</text>' +
    parts +
    '<text x="320" y="330" text-anchor="middle">Mean energy per query (J)</text></svg>'
  )
}
function comparisonChart(values, learn = false) {
  const data = values.filter((v) => v.joules != null)
  if (!data.length) return '<p>Energy readings are unavailable.</p>'
  const series = data.map((p) => ({
    x: learn ? p.questions : p.joules,
    y: p.accuracy,
    label: learn ? p.questions + ' questions' : p.quality + '% threshold',
    j: p.joules
  }))
  const min = Math.min(...series.map((p) => p.x)),
    max = Math.max(...series.map((p) => p.x))
  const lo = Math.max(0, Math.min(...series.map((p) => p.y)) - 0.02),
    hi = Math.min(1, Math.max(...series.map((p) => p.y)) + 0.02)
  const x = (p) => (max === min ? 233 : 56 + (354 * (p.x - min)) / (max - min))
  const y = (p) => 155 - (127 * (p.y - lo)) / (hi - lo)
  const axis = learn ? 'Training questions' : 'Mean joules'
  let content = ''
  for (let i = 0; i <= 2; i++) {
    const cy = 155 - i * 63.5
    content +=
      '<path d="M56 ' +
      cy +
      'H410" stroke="#e1e9e3"/><text x="48" y="' +
      (cy + 4) +
      '" text-anchor="end">' +
      percent(lo + ((hi - lo) * i) / 2) +
      '</text>'
    if (max !== min || i === 1)
      content +=
        '<text x="' +
        (56 + 177 * i) +
        '" y="177" text-anchor="middle">' +
        format(min + ((max - min) * i) / 2, 2) +
        '</text>'
  }
  content +=
    '<polyline points="' +
    series.map((p) => x(p) + ',' + y(p)).join(' ') +
    '" fill="none" stroke="#087857" stroke-width="2"/>'
  for (const p of series)
    content +=
      '<circle cx="' +
      x(p) +
      '" cy="' +
      y(p) +
      '" r="5" fill="#087857" stroke="white"><title>' +
      p.label +
      ' · ' +
      percent(p.y) +
      ' · ' +
      format(p.j, 2) +
      ' J</title></circle>'
  return (
    '<svg class="plot" viewBox="0 0 445 210" role="img" aria-label="Exact match by ' +
    axis +
    '"><text x="56" y="14">Exact match</text>' +
    content +
    '<text x="233" y="202" text-anchor="middle">' +
    axis +
    '</text></svg>'
  )
}
function diagnostics(r) {
  const { target: t, router: m, repeatability: cv, replay: sim } = r
  const sample = r.repeatStats
  const titles = {
    reference: 'Full routing policy',
    taskOnly: 'Task defaults only',
    noRetrieval: 'Without retrieval',
    noCompression: 'Without compression',
    noVerifier: 'Without verification',
    noLearning: 'Without learning'
  }
  const lookup = (title, values, key) =>
    wrapTable(
      [title, 'Exact match', 'Mean J', 'J / correct'],
      values.map((p) => tr([p[key], percent(p.accuracy), format(p.joules, 2), format(p.joulesPerCorrect, 2)]))
    )
  const variants = [
    ['Seeded random', sim.random],
    ['Rules', sim.rules],
    ['Oracle', sim.oracle],
    ...Object.entries(sim.ablations).map(([k, v]) => [titles[k], v])
  ]
  const chart = (title, values, learning) =>
    '<article><h2>' +
    title +
    '</h2>' +
    comparisonChart(values, learning) +
    '<details><summary>Show values</summary>' +
    lookup(learning ? 'Questions' : 'Target %', values, learning ? 'questions' : 'quality') +
    '</details></article>'
  const tables = Object.entries(r.byDataset)
    .map(
      ([key, data]) =>
        '<details><summary>' +
        esc(key.toUpperCase()) +
        ' · held-out results</summary>' +
        wrapTable(
          ['Policy', 'Correct', 'Accuracy', 'Mean J', 'SD (J)'],
          data.map((s) =>
            tr([
              name(s.policy),
              s.correct + ' / ' + s.n,
              percent(s.accuracy),
              format(s.joules, 2),
              format(s.energySD, 2)
            ])
          )
        ) +
        '</details>'
    )
    .join('')
  const promote =
    m.approved && r.id !== state.router?.active
      ? '<button class="secondary" id="applyVersion">Use this router</button>'
      : ''
  const rollback = state.router?.active
    ? '<button class="secondary" id="rollback">Restore previous router</button>'
    : ''
  return (
    '<article class="spaced"><h2>Measurement quality</h2><p class="' +
    (cv.pass ? 'note' : 'warn') +
    '">' +
    (cv.cv == null
      ? 'Probe energy unavailable.'
      : percent(cv.cv) +
        ' variation across ' +
        cv.n +
        ' repeated probes. ' +
        (cv.pass
          ? 'Below the 10% limit.'
          : 'At or above the 10% limit. Treat energy comparisons as exploratory.')) +
    (sample?.pairs
      ? '</p><p>Separate repeat study · ' + format(sample.calls) + ' calls on ' + sample.questions +
        ' questions. Median energy variation was ' + percent(sample.medianCV) + '. ' +
        sample.atLimit + ' of ' + sample.pairs + ' question-policy pairs reached or exceeded 10%.'
      : '') +
    '</p><p>Idle power · CPU ' +
    format(r.idle.cpuW, 2) +
    ' W · GPU ' +
    format(r.idle.gpuW, 2) +
    ' W. Net energy excludes idle consumption.</p>' +
    wrapTable(
      [
        'Policy',
        'Gross J',
        'Net J ± SD',
        'J / correct',
        'Median ms',
        'Routing ms',
        'Oracle match',
        'Retries',
        'Below idle'
      ],
      r.summary.map((s) =>
        tr([
          badge(s.policy),
          format(s.grossJ, 2),
          format(s.joules, 2) + ' ± ' + format(s.energySD, 2),
          format(s.joulesPerCorrect, 2),
          format(s.medianMs),
          format(s.routingMs, 2),
          s.oracleAgreement == null ? '—' : percent(s.oracleAgreement),
          s.retries,
          s.belowIdle
        ])
      )
    ) +
    '<p class="note">Target · ' +
    t.savingsPercent +
    '% less net energy ' + accuracyGoal(t) + ' versus direct 4B. ' +
    (t.met == null
      ? 'Insufficient measurements.'
      : (t.met ? 'Met' : 'Missed') +
        ' on this run. Accuracy difference ' +
        format(-t.observedLoss, 2) +
        ' pp.') +
    '</p>' +
    tables +
    '</article>' +
    '<article class="spaced"><h2>Router validation</h2><p>' +
    esc(m.decision) +
    ' · ' +
    esc(m.version) +
    ' · ' +
    m.quality +
    '% quality target</p>' +
    '<p>Rules ' +
    percent(m.baseline.accuracy) +
    ' vs. candidate ' +
    (m.proposed ? percent(m.proposed.accuracy) : 'unavailable') +
    ' exact match on validation. The test set stays outside training and selection.</p>' +
    (m.profile?.allocation
      ? '<p class="note">Task defaults · ' +
        Object.entries(m.profile.allocation).map(([task, route]) => esc(task) + ' → ' + name(route)).join(' · ') +
        '. Resource limits still apply.</p>'
      : '') +
    (m.profile?.complexity?.threshold != null
      ? '<p class="note">Short lookups can start on 0.6B when a retry fits. An answer must appear in the source, ' +
        'add information to the question and reach ' + percent(m.profile.complexity.threshold) +
        ' mean token confidence. This score measures generation confidence, not accuracy.</p>'
      : '') +
    '<div class="actions">' +
    promote +
    rollback +
    '</div></article>' +
    '<article class="spaced"><h2>Baseline and ablation estimates</h2><p>Replaying the same fixed responses estimates how each change affects the test set. These estimates exclude live routing overhead.</p>' +
    wrapTable(
      ['Simulation', 'Exact match', 'Mean J', 'J / correct'],
      variants.map(([title, s]) =>
        tr([title, s ? percent(s.accuracy) : '—', format(s?.joules, 2), format(s?.joulesPerCorrect, 2)])
      )
    ) +
    '<p class="note">The oracle picks the lowest-energy correct response when one exists, then the cheapest measured attempt otherwise.</p></article>' +
    '<div class="comparison spaced">' +
    chart('Threshold sweep · test replay', sim.sweep, false) +
    chart('Learning curve · validation', m.learningCurve, true) +
    '</div>'
  )
}
async function switchRouter(id, shown) {
  state.router = await get('router', { id })
  budget.quality = state.router.quality ?? state.profiles[$('preset').value].quality
  reportView(shown)
  toast('Active router · ' + state.router.version)
}
function runScope(r) {
  const train = r.router?.learningCurve?.at(-1)?.questions
  const validation = r.router?.baseline?.n
  const test = r.questions
  const split = train && validation
    ? '<strong>' + format(train + validation + test) + ' questions</strong> · ' +
      format(train) + ' training · ' + format(validation) + ' validation · '
    : ''
  return split + format(test) + ' held out · ' + r.repeats + (r.repeats === 1 ? ' pass' : ' passes') +
    ' · ' + format(r.sampleCount) + ' test results'
}
function accuracyGoal(target) {
  return target.accuracyLossPoints === 0
    ? 'with no accuracy loss'
    : 'with at most ' + target.accuracyLossPoints + ' percentage points of accuracy loss'
}
function arithmeticResults(r) {
  const group = r.byDataset?.gsm8k
  if (!group || !['compact-v1', 'complexity-v1', 'complexity-v2'].includes(r.options?.optimizer)) return ''
  const eco = group.find((s) => s.policy === 'eco')
  const direct = group.find((s) => s.policy === 'large')
  return '<h3>GSM8K arithmetic</h3><p>' + percent(eco.accuracy) + ' exact match for EcoAgent vs. ' +
    percent(direct.accuracy) + ' for direct 4B. Mean energy was ' + format(eco.joules, 2) + ' vs. ' +
    format(direct.joules, 2) + ' J.</p><p class="note">Direct routes use worked equations. ' +
    'Compression routes generate one expression for a local calculator. All routes have the same ' +
    r.budget.maxOutput + '-token arithmetic limit. Protocol 5 used a different answer format.</p>'
}
function datasetComparison(r) {
  if (r.options?.suite !== 'public') return ''
  const names = { gsm8k: 'GSM8K', mmlu: 'MMLU', hotpotqa: 'HotpotQA' }
  return '<h3>Correct answers on held-out questions</h3>' +
    wrapTable(
      ['Dataset', 'EcoAgent', 'Direct 4B', 'Difference'],
      Object.entries(r.byDataset).map(([key, group]) => {
        const a = group.find((s) => s.policy === 'eco')
        const b = group.find((s) => s.policy === 'large')
        const delta = a.correct - b.correct
        return tr([names[key] || esc(key), a.correct + ' / ' + a.n, b.correct + ' / ' + b.n,
          (delta > 0 ? '+' : '') + delta])
      })
    )
}
function routingSummary(r) {
  const mix = r.modelMix
  if (!mix) return ''
  const coverage = r.coverage
  const counts = (title, row) => tr([title, row.initial.small || 0, row.escalations,
    row.final.small || 0, row.final.large || 0])
  return '<section id="model-mix"><h3>Model usage</h3>' +
    wrapTable(
      ['Model', 'First attempt', 'Final attempt', 'Correct'],
      [['small', '0.6B'], ['large', '4B']].map(([key, label]) =>
        tr([label, mix.initial[key] || 0, mix.final[key] || 0, mix.finalCorrect[key] || 0])
      )
    ) +
    '<p class="note">' + format(mix.escalations) + (mix.escalations === 1 ? ' retry' : ' retries') +
    ' from 0.6B to 4B. Both attempts count toward energy and latency.' +
    (mix.unserved ? ' Requests with no model call · ' + format(mix.unserved) + '.' : '') +
    '</p>' +
    (coverage
      ? '<h3>Routing across workloads</h3>' + wrapTable(
          ['Scope', '0.6B first', 'Retries', '0.6B final', '4B final'],
          [counts('Public test', mix), counts('All public', coverage.public),
            counts('Local test', r.followup?.local || coverage.local)]
        ) + '<p class="note">All public includes training and validation prompts. Only the public test contributes to the headline score. Local prompts use the same frozen router.</p>'
        + (r.followup
          ? '<p class="note">Local results after the factual prompt fix · ' +
            r.followup.localResults.map((s) => (s.policy === 'eco' ? 'EcoAgent ' : 'Task defaults ') +
              s.correct + '/' + s.n).join(' · ') + '. Earlier results remain available in coverage.json.</p>'
          : '')
      : '') + '</section>'
}
function reportView(id) {
  const r = reportList.find((r) => r.id === id) || reportList[0]
  if (!r)
    return html(
      'report',
      '<article><h2>No benchmarks yet</h2><p>Run the local evaluation to measure each policy on the same test set.</p></article>'
    )
  const rows = [...r.summary].sort((a, b) => b.accuracy - a.accuracy)
  const a = rows.find((s) => s.policy === 'eco'),
    b = rows.find((s) => s.policy === 'large')
  const diff = a.joules != null && b.joules && !a.rejected && !b.rejected ? 1 - a.joules / b.joules : null
  const pdfs = (r.pdfs || []).map((file) =>
    '<a href="/export/' + r.id + '/' + esc(file) + '" download>' + icon('download') +
    (file.includes('Benchmark') ? 'Benchmark report' : 'Technical guide') + ' (PDF)</a>'
  ).join('')
  const links = [
    'GreenAgentBench.csv',
    'GreenAgentBench.jsonl',
    'report.json',
    'calibration.jsonl',
    ...(r.repeatSample ? ['repeat-sample.json'] : []),
    ...(r.coverage ? ['coverage.json'] : []),
    ...(r.followup ? ['local-check.json'] : []),
    ...(r.protocol >= 4 ? ['matrix.jsonl', 'adaptive.jsonl', 'plan.json'] : [])
  ]
    .map((f) => '<a href="/export/' + r.id + '/' + f + '" download>' + icon('download') + f + '</a>')
    .join('')
  const interval = (values) => values.map((v) => format(v, 1)).join(' to ')
  const paired = r.paired?.large
  const uncertainty = paired
    ? '<details><summary>Uncertainty versus the large model</summary><p>Paired 95% bootstrap intervals over ' +
      paired.items +
      ' questions, with repeated passes averaged within each question.</p><p>Exact match difference in percentage points · ' +
      interval(paired.deltaAccuracyPP95) +
      '</p><p>Energy savings in percent · ' +
      interval(paired.energySavingsPct95) +
      '</p><p class="note">These intervals describe sensitivity to this set of questions. They exclude sensor error.</p></details>'
    : ''
  html(
    'report',
    '<div class="report-head between"><select aria-label="Benchmark date" id="choose" class="chooser">' +
      reportList
        .map(
          (s) =>
            '<option value="' +
            s.id +
            '" ' +
            (s.id === r.id ? 'selected' : '') +
            '>' +
            date(s.started) +
            (s.protocol >= 4
              ? ' · ' + (s.options.suite === 'public' ? 'Public' : 'Local') +
                (s.protocol >= 5 ? ' · Python · Protocol ' : ' · Archive v') + s.protocol
              : ' · Archive v3') +
            '</option>'
        )
        .join('') +
      '</select>' + (pdfs ? '<div class="report-pdfs">' + pdfs + '</div>' : '') +
      '<p>' + runScope(r) + '</p></div>' +
      '<div class="comparison"><article><h2>' +
      icon('chart-scatter') +
      'Accuracy and energy</h2>' +
      plot(rows) +
      '<p class="note">The dashed line connects Pareto-efficient policies. Higher accuracy and lower energy are better.</p><div class="legend-list">' +
      rows
        .filter((s) => s.frontier)
        .map((s) => badge(s.policy))
        .join('') +
      '</div>' + datasetComparison(r) + arithmeticResults(r) + '</article>' +
      '<article><h2>' +
      icon('leaf') +
      'EcoAgent results</h2>' +
      metrics([
        ['Exact match', percent(a.accuracy)],
        ['Energy / query', format(a.joules, 2) + ' J'],
        ...(r.options?.optimizer && diff != null
          ? [
              ['Energy saved vs. 4B', percent(diff)],
              ['Accuracy vs. 4B', (a.accuracy > b.accuracy ? '+' : '') +
                format((a.accuracy - b.accuracy) * 100, 1) + ' pp']
            ]
          : [])
      ]) +
      '<p>EcoAgent answered ' + a.correct + ' of ' + a.n + ' correctly. Direct 4B answered ' +
      b.correct + ' correctly. ' +
      (diff == null
        ? 'Comparison unavailable. Check the sensors and rejected requests.'
        : r.options?.optimizer ? 'Direct 4B used ' + format(b.joules, 2) + ' J per query.'
        : 'EcoAgent used ' + percent(Math.abs(diff)) +
          (diff >= 0 ? ' less' : ' more') +
          ' energy per query than direct 4B.') +
      '</p>' +
      (r.protocol >= 4 && !r.repeatability.pass
        ? '<p class="warn">Exploratory energy comparison · ' +
          (r.repeatability.cv == null
            ? 'probe incomplete'
            : percent(r.repeatability.cv) + ' probe variation') +
          '</p>'
        : '') +
      routingSummary(r) +
      '<h3>Final routes</h3>' +
      Object.keys(policies)
        .slice(1)
        .filter((k) => rows.some((s) => s.policy === k))
        .map(
          (k) =>
            '<div class="distribution">' +
            badge(k) +
            '<div><b style="background:' +
            policies[k][3] +
            ';width:' +
            ((r.routes[k] || 0) * 100) / a.n +
            '%"></b></div><span>' +
            format(r.routes[k] || 0) +
            '</span></div>'
        )
        .join('') +
      '<p class="note">' +
      a.short +
      ' of ' +
      a.n +
      ' adaptive runs had short measurement windows.' +
      (r.repeats > 1 ? ' Repeated passes share questions.' : '') + '</p>' +
      (r.target?.met != null && paired
        ? '<h3>Energy target ' + (r.target.met ? 'met' : 'missed') + '</h3><p>The target was ' +
          r.target.savingsPercent + '% less energy per query ' + accuracyGoal(r.target) +
          '. The 95% interval for savings was ' + interval(paired.energySavingsPct95) +
          '%. The accuracy difference ranged from ' + interval(paired.deltaAccuracyPP95) + ' percentage points.</p>'
        : '') +
      (diff != null && a.joulesPerCorrect != null && b.joulesPerCorrect != null
        ? '<h3>Energy per correct answer</h3><p>' + format(a.joulesPerCorrect, 2) +
          ' J for EcoAgent vs. ' + format(b.joulesPerCorrect, 2) +
          ' J for direct 4B, including the energy used by unsuccessful attempts.</p>'
        : '') +
      '</article></div>' +
      '<article class="spaced"><h2>Policy comparison</h2>' +
      wrapTable(
        [
          'Policy',
          'Correct',
          'Accuracy',
          'Energy',
          'CPU',
          'GPU',
          r.protocol >= 4 ? 'CO₂' : 'CO₂e',
          'Mean time',
          'P95 time',
          'Tokens',
          'Frontier'
        ],
        rows.map((s) =>
          tr([
            badge(s.policy),
            s.correct + ' / ' + s.n,
            percent(s.accuracy),
            format(s.joules, 2) + ' J',
            format(s.cpuJ, 2) + ' J',
            format(s.gpuJ, 2) + ' J',
            format(s.carbon, 2) + ' mg',
            format(s.ms) + ' ms',
            format(s.p95Ms) + ' ms',
            format(s.tokens),
            s.frontier ? 'Yes' : '—'
          ])
        )
      ) +
      '<p class="note">Means include all attempts. Rejected or truncated responses count as incorrect. Exact match can miss correct answers written as sentences.</p>' +
      '<details><summary>Task breakdown and limits</summary>' +
      wrapTable(
        ['Policy', ...Object.keys(r.byCategory).map((k) => types[k]), 'Limited', 'Rejected', 'Metered'],
        rows.map((s) =>
          tr([
            name(s.policy),
            ...Object.values(r.byCategory).map((group) =>
              percent(group.find((g) => g.policy === s.policy).accuracy)
            ),
            s.limited,
            s.rejected,
            s.measured + ' / ' + s.n
          ])
        )
      ) +
      '</details>' +
      uncertainty +
      '<details><summary>Experiment settings</summary><p>' +
      esc(r.hardware.cpu) +
      ' · ' +
      esc(r.hardware.devices.join(', ')) +
      ' · ' +
      esc(r.hardware.backend) +
      (r.hardware.python ? ' · Python ' + esc(r.hardware.python) : '') +
      '</p><p>' +
      esc(r.hardware.meters.cpu) +
      ' · ' +
      esc(r.hardware.meters.gpu) +
      ' · ' +
      r.budget.intensity +
      (r.protocol >= 4 ? ' g CO₂/kWh' : ' g CO₂e/kWh') +
      '</p><p>Seed ' +
      r.seed +
      ' · ' +
      r.calibration +
      ' calibration runs · Quality target ' +
      r.budget.quality +
      '%' +
      (r.total ? '</p><p>' + format(r.total) + ' fixed requests · ' + format(a.n) +
        ' adaptive requests · ' + format(r.total + a.n) + ' total' : '') +
      '</p><p>' +
      r.budget.tokens +
      ' total tokens · ' +
      r.budget.maxOutput +
      (r.options?.shortCap
        ? ' arithmetic output tokens · ' + Math.min(r.options.shortCap, r.budget.maxOutput) +
          ' output tokens on other tasks · '
        : ' output tokens · ') +
      r.budget.joules +
      ' J · ' +
      r.budget.carbon +
      (r.protocol >= 4 ? ' mg CO₂ · ' : ' mg CO₂e · ') +
      r.budget.latency +
      ' ms</p></details>' +
      '<div class="downloads">' +
      links +
      '</div></article>' +
      (r.protocol >= 4 ? diagnostics(r) : '')
  )
  if ($('applyVersion')) $('applyVersion').onclick = () => switchRouter(r.id, r.id)
  if ($('rollback')) $('rollback').onclick = () => switchRouter('rollback', r.id)
  $('choose').onchange = () => reportView($('choose').value)
}
async function loadReports() {
  reportList = await get('reports')
  reportView()
}
function progress(p) {
  $('progress').hidden = false
  html(
    'progress',
    '<article><div class="between"><h3>' +
      esc(p.phase || 'Preparing') +
      ' · ' +
      (p.current || 0) +
      ' / ' +
      (p.total || '…') +
      '</h3><button id="stopBench">Stop</button></div><progress value="' +
      (p.current || 0) +
      '" max="' +
      (p.total || 1) +
      '"></progress></article>'
  )
  $('stopBench').onclick = () => get('stop', {})
}
async function runBenchmark(options) {
  busy = 'benchmark'
  refreshControls()
  progress({})
  try {
    await stream('benchmark', options, (type, data) => {
      if (type === 'progress') progress(data)
    })
    await loadReports()
    toast('Benchmark saved.')
  } catch (err) {
    toast(err.message)
  } finally {
    busy = ''
    refreshControls()
    $('progress').hidden = true
  }
}
$('newBench').onclick = () => {
  modal(
    'Run benchmark',
    '<p>Run six fixed strategies, then score adaptive routing on a held-out set. Each experiment includes a ten-run stability check.</p>' +
      '<label class="field">Question set<select id="suite"><option value="local">Local · 80</option><option value="public" ' +
      (state.publicReady ? '' : 'disabled') +
      '>Public · 900</option></select></label>' +
      (state.publicReady ? '' : '<p class="note">Run python -m ecoagent datasets to enable public data.</p>') +
      field('repeat', 'Test passes', 1, 1, 5) +
      field('seed', 'Shuffle seed', 42, 0, 4294967295) +
      field('factor', 'Grid intensity (g CO₂/kWh)', budget.intensity, 0, 3000) +
      field('out', 'Output cap per question', 24, 1, 512) +
      check('reasonBench', 'Allow arithmetic working (increase output cap)', false) +
      '<p class="note" id="publicCaps" hidden>For public questions, the output cap applies to arithmetic. Other answers use at most 24 tokens. Compact arithmetic uses the local calculator.</p>' +
      check('verifyBench', 'Check weak answers', true) +
      '<label class="field">Calibrate before the test<input type="checkbox" id="cal" checked></label><label class="field">Apply current lab budgets<input type="checkbox" id="custom"></label>' +
      '<p class="note">Default limits are 1,024 tokens, 250 J, 40 mg CO₂ and 5,000 ms. The output cap above applies to both settings. The public set requires at least 5,580 calls.</p>',
    () => {
      if (!validateModal()) return false
      runBenchmark({
        suite: $('suite').value,
        reasoning: $('reasonBench').checked,
        verify: $('verifyBench').checked,
        repeats: +$('f-repeat').value,
        seed: +$('f-seed').value,
        calibrate: $('cal').checked,
        budget: {
          ...($('custom').checked ? budget : {}),
          intensity: +$('f-factor').value,
          maxOutput: +$('f-out').value
        }
      })
    },
    'Start evaluation'
  )
  $('suite').onchange = () => {
    const isPublic = $('suite').value === 'public'
    $('f-out').value = isPublic ? 96 : 24
    $('reasonBench').checked = isPublic
    $('reasonBench').disabled = isPublic
    $('publicCaps').hidden = !isPublic
  }
}
async function loadHistory() {
  history = await get('history')
  html(
    'log',
    '<article><h2>Recent queries</h2>' +
      (history.length
        ? wrapTable(
            ['Prompt', 'Route', 'Status', 'Tokens', 'Energy', 'Carbon', 'Time', 'Run date'],
            history.map((r, i) =>
              tr([
                r.expired
                  ? 'Text expired'
                  : '<button class="recall" data-index="' + i + '">' + esc(r.query) + '</button>',
                name(r.route),
                r.status,
                r.tokens,
                format(r.joules, 2) + ' J',
                format(r.carbon, 2) + ' mg',
                format(r.ms) + ' ms',
                date(r.timestamp)
              ])
            )
          )
        : '<p class="spaced">Your queries will appear here after your first run.</p>') +
      '</article>'
  )
  $('log').onclick = (e) => {
    const btn = e.target.closest('button')
    if (!btn || busy) return
    const r = history[btn.dataset.index]
    $('query').value = r.query
    count()
    setContext(r.context)
    $('policy').value = r.policy
    $('preset').value = r.preset || 'Balanced'
    budget = { ...r.budget, maxOutput: Math.min(512, r.budget.maxOutput) }
    controls()
    $('result').hidden = false
    renderResult(r)
    location.hash = 'lab'
  }
}
let codexInstalled = false
let codexTimer, codexRefreshId = 0
let comparisonData, optimizationData
const cliModes = [...document.querySelectorAll('input[name="cliMode"]')]
const cliMode = () => {
  const mode = cliModes.find((item) => item.checked).value
  if (mode === 'route') return $('routeMode').value
  if (mode === 'compare' && $('cliTriple').checked) return 'compare-optimized'
  if (mode === 'optimize' && !$('cliCache').checked) return 'fresh'
  return mode
}
const codingModes = ['coding', 'compare-coding', 'repair', 'compare-repair', 'refine', 'compare-refine']
const cliHints = {
  refine: 'Check exact categories, Python sequences and SQLite queries. Unresolved tasks go to Codex in read-only mode.',
  'compare-refine': 'Compare Phase 9 with a separate Codex answer. Only the task and type or schema information leave this device.',
  repair: 'Check Python or SQLite locally. Qwen 4B can revise a failed draft twice before a read-only Codex handoff.',
  'compare-repair': 'Test local repair against a separate Codex answer. The checks stay on this device.',
  route: 'Choose a local model or Codex. Weak local answers can escalate to Codex.',
  adaptive: 'Use past results for this task type. Limited history falls back to automatic routing.',
  verified: 'Check supported source lookups and code traces locally. Unresolved tasks can go to Codex.',
  coding: 'Test a Python expression or SQLite query. Codex handles gaps in test coverage or failed Qwen attempts.',
  'compare-coding': 'Check Qwen first, then measure an independent Codex answer. A fallback uses one extra call.',
  'compare-verified': 'Run an independent Codex baseline, then use verified routing. References stay with the local scorer.',
  'compare-adaptive': 'Compare a fresh Codex answer with adaptive routing. A reference lets future tasks learn from the local attempts.',
  'local-only': 'Use Qwen on this computer. No task or source is sent to Codex, even if local verification fails.',
  'compare-route': 'Run a fresh Codex baseline, then route independently. Only the local scorer sees your reference.',
  standard: 'Codex explores the workspace on its own.',
  rag: 'Attach the most relevant code excerpts to one task.',
  optimize: 'Compress the request and check for a matching local answer before calling Codex.',
  fresh: 'Compress the request and call Codex once without reading or saving answers.',
  compare: 'Two calls · Standard and Code RAG.',
  'compare-optimized': 'Three calls · Standard, Code RAG and Optimized. Eligible optimized answers are saved locally for 24 hours.'
}

function refreshCodexControls() {
  const running = busy === 'codex'
  const prompt = $('codexPrompt')
  prompt.disabled = running
  cliModes.forEach((input) => { input.disabled = running })
  const mode = cliMode()
  const scoring = ['compare-route', 'compare-adaptive', 'compare-verified'].includes(mode)
  const automatic = ['route', 'adaptive', 'verified'].includes(mode)
  const coding = codingModes.includes(mode)
  $('routeOptions').hidden = !(scoring || automatic || coding || mode === 'local-only')
  $('codingOptions').hidden = !coding
  $('codingChecks').disabled = $('pythonExample').disabled = $('sqlExample').disabled = running
  $('codexExample').hidden = $('codexPreview').hidden = coding
  $('routeScoring').hidden = !scoring
  $('routeMode').disabled = $('routeReference').disabled = running
  $('cliProvider').hidden = mode === 'local-only'
  $('cliTriple').disabled = $('cliCache').disabled = running
  $('cliThird').hidden = !['compare', 'compare-optimized'].includes(mode)
  $('cliReuse').hidden = !['optimize', 'fresh'].includes(cliMode())
  $('clearAnswers').disabled = !!busy
  $('cliHint').textContent = cliHints[cliMode()]
  $('codexPreview').disabled = !!busy || !prompt.value.trim()
  $('codexExample').disabled = running
  $('codexCount').textContent = format(prompt.value.length) + ' / 24,000'
  const available = ['local-only', 'coding', 'repair', 'refine'].includes(mode) ? state.ready : (codexInstalled || (automatic && state.ready))
  const waitForLocal = !state.ready && (coding || scoring || (automatic && state.loading))
  $('codexRun').disabled = !running && (!!busy || !available || waitForLocal || !prompt.value.trim() ||
    (coding && !$('codingChecks').value.trim()))
  $('codexRun').classList.toggle('stop', running)
  const label = {standard: 'Run Codex', rag: 'Run with RAG', optimize: 'Run optimized',
    route: 'Route task', 'local-only': 'Run locally', 'compare-route': 'Compare routing',
    adaptive: 'Route adaptively', 'compare-adaptive': 'Compare adaptive',
    verified: 'Verify and route', 'compare-verified': 'Compare verified',
    coding: 'Test and route', 'compare-coding': 'Compare coding',
    repair: 'Test and repair', 'compare-repair': 'Compare Phase 8',
    refine: 'Test and refine', 'compare-refine': 'Compare Phase 9',
    fresh: 'Run fresh', compare: 'Compare 2 runs', 'compare-optimized': 'Compare 3 runs'}[mode]
  html('codexRun', running ? icon('square') + 'Stop Codex' : icon('play') + label + ' <kbd>Ctrl ↵</kbd>')
}

function showSavings() {
  const pair = comparisonData.recent.find((p) => p.pair_id === $('cliPair').value)
  const data = pair || comparisonData.totals
  if (!data) {
    html('cliSavings', '<p class="cli-empty">Choose Compare to measure the same task twice. Only complete pairs count toward savings.</p>')
    return
  }
  const { before, after, fraction, saved } = data
  const peak = Math.max(before, after, 1)
  const bar = (name, value, key) =>
    '<div class="cli-bar"><span>' + name + '</span><div><b class="' + key + '" style="width:' +
    (100 * value / peak) + '%"></b></div><strong>' + format(value) + '</strong></div>'
  const subtitle = pair ? format(pair.excerpts) + ' excerpts · ' + format(pair.context_chars) + ' characters'
    : format(comparisonData.count) + (comparisonData.count === 1 ? ' completed pair' : ' completed pairs')
  const head = saved > 0 ? 'fewer tokens' : saved < 0 ? 'more tokens' : 'change'
  const delta = (value) => value == null ? '—' : (value > 0 ? '+' : '') + format(value)
  const breakdown = [
    ['Input', (r) => r.input], ['Cached input', (r) => r.cached],
    ['Uncached input', (r) => r.cached == null ? null : r.input - r.cached],
    ['Output', (r) => r.output]
  ].map(([title, get]) => {
    const x = get(data.standard), y = get(data.rag)
    return '<div><span>' + title + '</span><b>' + format(x) + ' → ' + format(y) +
      '</b><small>' + delta(x == null || y == null ? null : y - x) + '</small></div>'
  }).join('')
  html('cliSavings', '<div class="cli-compare"><div class="cli-delta' + (saved < 0 ? ' increase' : '') +
    '"><div><strong>' + (fraction == null ? '—' : percent(Math.abs(fraction))) +
    '</strong> ' + head + '</div><b>' + format(Math.abs(saved)) +
    (saved < 0 ? ' additional tokens' : ' tokens saved') +
    '</b><p class="note">' + subtitle + '</p></div><div class="cli-bars">' +
    bar('Standard', before, 'cli-base') + bar('Code RAG', after, 'cli-input') +
    '<p class="note">Total tokens · Input + output, including cached input</p></div></div>' +
    '<div class="cli-breakdown">' + breakdown + '</div>' +
    '<p class="note">Change from Standard to Code RAG. Running both used ' + format(before + after) +
    ' tokens. Savings describe using RAG alone for these tasks. Costs and answer quality can vary.</p>')
}

function loadSavings(comparisons) {
  if (!comparisons || JSON.stringify(comparisons) === JSON.stringify(comparisonData)) return
  comparisonData = comparisons
  const select = $('cliPair')
  const selected = select.value
  select.hidden = !comparisons.count
  select.replaceChildren(new Option('All comparisons', 'all'), ...comparisons.recent.map((p) =>
    new Option(date(p.timestamp) + ' · ' + (p.source === 'terminal' ? 'Terminal' : 'Dashboard'), p.pair_id)))
  if (comparisons.recent.some((p) => p.pair_id === selected)) select.value = selected
  showSavings()
}
$('cliPair').onchange = showSavings

function showOptimization() {
  const pair = optimizationData.recent.find((p) => p.pair_id === $('optPair').value)
  const data = pair || optimizationData.totals
  if (!data) {
    html('optSavings', '<p class="cli-empty">Choose Compare and check Include Optimized to measure three fresh calls.</p>')
    return
  }
  const { standard, rag, optimized, overall, compression } = data
  const peak = Math.max(1, standard, rag, optimized)
  const bar = (title, value, color) =>
    '<div class="cli-bar"><span>' + title + '</span><div><b class="' + color + '" style="width:' +
    (100 * value / peak) + '%"></b></div><strong>' + format(value) + '</strong></div>'
  const change = (n) => n === 0 ? 'No change in' : format(Math.abs(n)) + (n < 0 ? ' more' : ' fewer')
  const rate = (part) => part.fraction == null ? '—' : percent(Math.abs(part.fraction))
  const summary = overall.saved === 0 ? 'change' : overall.saved > 0 ? 'fewer tokens' : 'more tokens'
  const title = pair ? 'One comparison' : format(optimizationData.count) +
    (optimizationData.count === 1 ? ' comparison' : ' comparisons')
  html('optSavings', '<div class="cli-compare"><div class="cli-delta' + (overall.saved < 0 ? ' increase' : '') +
    '"><div><strong>' + rate(overall) + '</strong> ' + summary + '</div><b>' +
    change(overall.saved) + ' tokens vs Standard</b><p class="note">' + title + ' · Fresh calls only</p></div>' +
    '<div class="cli-bars">' + bar('Standard', standard, 'cli-base') + bar('Code RAG', rag, 'cli-output') +
    bar('Optimized', optimized, 'cli-input') + '</div></div>' +
    '<div class="cli-breakdown opt-breakdown">' +
    '<div>RAG → Optimized<b>' + change(compression.saved) + ' tokens</b>' +
      (compression.fraction == null ? '' : '<small>' + rate(compression) +
        (compression.saved < 0 ? ' increase' : compression.saved > 0 ? ' reduction' : ' change') + ' vs Code RAG</small>') + '</div>' +
    '<div>Input tokens<b>' + format(data.rag_input) + ' → ' + format(data.optimized_input) + '</b></div>' +
    '<div>Request characters<b>' + format(data.original_chars) + ' → ' + format(data.sent_chars) + '</b></div>' +
    '<div>All three modes used<b>' + format(standard + rag + optimized) + ' tokens</b></div></div>' +
    '<p class="note">Bars include provider-cached input and output. Tool use and answer length can change the result. Local hits are counted separately.</p>')
}

function loadOptimization(data) {
  if (!data || JSON.stringify(data) === JSON.stringify(optimizationData)) return
  optimizationData = data
  const select = $('optPair')
  const selected = select.value
  select.hidden = !data.count
  select.replaceChildren(new Option('All three-run comparisons', 'all'), ...data.recent.map((p) =>
    new Option(date(p.timestamp) + ' · ' + (p.source === 'terminal' ? 'Terminal' : 'Dashboard'), p.pair_id)))
  if (data.recent.some((p) => p.pair_id === selected)) select.value = selected
  const c = data.cache
  html('cacheSummary', '<b>' + format(c.hits) + ' local hits</b> · ' + format(c.semantic) +
    ' semantic · ' + format(c.exact) + ' exact · All time' +
    (c.hits ? '<span class="cli-tag ok">0 new tokens</span>' : ''))
  showOptimization()
}
$('optPair').onchange = showOptimization
$('clearAnswers').onclick = async () => {
  if (!confirm('Clear all cached Codex answers for this EcoAgent installation? Usage history will stay intact.')) return
  try {
    const response = await get('codex-cache-clear', {})
    toast('Cleared ' + format(response.cleared) + ' saved answers.')
  } catch (err) {
    codexStatus(err.message, true)
  }
}

function showContext(context, preview, compression) {
  const { matches, method, files, chunks, refreshed, chars } = context
  $('codexContext').hidden = false
  html('codexContext', '<div class="between"><h2>' + icon('database') +
    (preview ? 'Local preview' : 'Retrieved code') + '</h2><span class="cli-tag">' + esc(method) + '</span></div>' +
    '<p>' + format(files) + ' files · ' + format(chunks) + ' chunks · ' + format(refreshed) +
    ' files refreshed · ' + format(chars) + ' context characters</p>' +
    (matches.length ? matches.map((hit) =>
      '<details><summary><code>' + esc(hit.path) + ':' + hit.start + '–' + hit.end +
      '</code> ' + esc(hit.symbol) + '</summary><pre>' + esc(hit.text) + '</pre></details>').join('')
      : '<p>No matching code. Try a file name or function name.</p>') +
    (compression ? '<details><summary>Optimized request · ' + format(compression.original_chars) + ' → ' +
      format(compression.sent_chars) + ' characters</summary><p class="note">' +
      (compression.supplied_only ? 'Supplied code only. Optimized omits all retrieved excerpts.' :
      'Task text after compression · ' + format(compression.deduplicated_excerpts) + ' repeated excerpts omitted') + '</p><pre>' +
      esc(compression.task) + '</pre></details>' : '') +
    (preview ? '<p class="note">Local search only. EcoAgent refreshes the excerpts before running.</p>' : ''))
}

function usageBreakdown(totals) {
  const { input_tokens: input, cached_input_tokens: cached, output_tokens: output,
    reasoning_output_tokens: reasoning, total_tokens: total } = totals
  const parts = [
    ['Input', input, 'input'],
    ['Cached input', cached, 'cached'],
    ['Output', output, 'output'],
    ['Reasoning output', reasoning, 'reasoning']
  ]
  const segments = [['input', input - (cached || 0)], ['cached', cached], ['output', output]]
  const meter = total > 0 ? segments.map(([key, n]) => n > 0
    ? '<span class="cli-' + key + '" style="width:' + (100 * n / total) + '%"></span>' : '').join('') : ''
  return '<div class="cli-amount"><strong>' + format(total) + '</strong> total tokens</div>' +
    '<p class="note">' + format(totals.measured) + ' of ' + format(totals.runs) +
    (totals.runs === 1 ? ' run measured' : ' runs measured') + ' · All time' +
    (totals.partial ? ' · ' + totals.partial + ' partial' : '') + '</p>' +
    '<div class="cli-meter" aria-hidden="true">' + meter + '</div>' +
    '<div class="cli-counters">' + parts.map(([label, n, key]) =>
      '<div><span><b class="cli-' + key + '"></b>' + label + '</span><strong>' + format(n) +
      '</strong></div>').join('') + '</div>' +
    (cached != null ? '<p class="note cli-fresh">' + format(input - cached) +
      ' uncached input tokens · ' + (input ? percent(cached / input) : '0%') + ' of input cached</p>' : '')
}

const routeNames = {small: 'Qwen 0.6B', large: 'Qwen 4B', codex: 'Codex', static: 'Static check'}
const routeMark = (v) => v == null ? '—' : v ? 'Correct' : 'Miss'
function routePath(r) {
  if (r.final === 'static') return routeNames.static
  const paths = r.attempts.map((a) => a.refine ? '4B refinement' : a.repair ? '4B repair' : routeNames[a.model])
  if (r.final === 'codex') paths.push('Codex')
  return paths.join(paths.length === 2 && r.initial === r.final ? ' + ' : ' → ')
}
function comparisonPolicies(study) {
  if (study?.refine) return {prior: 'Phase 8', current: 'Phase 9', key: 'previous', control: study.previous}
  if (study?.repair) return {prior: 'Phase 7', current: 'Phase 8', key: 'previous', control: study.previous}
  if (study?.coding) return {prior: 'Phase 6', current: 'Phase 7', key: 'previous', control: study.previous}
  if (study?.previous) return {prior: 'Phase 5', current: 'Phase 6', key: 'previous', control: study.previous}
  if (study?.fixed) return {prior: 'Fixed', current: 'Adaptive', key: 'fixed', control: study.fixed}
  return {current: 'Routed'}
}
let lastRouting
let routingData
function showRouting(data) {
  if (!data || JSON.stringify(data) === lastRouting) return
  lastRouting = JSON.stringify(data)
  const select = $('routeStudy')
  const latest = data.recent[0]
  const choice = latest?.id !== routingData?.recent[0]?.id ? latest?.batch : select.value
  routingData = data
  select.hidden = !data.studies.length
  select.replaceChildren(new Option('All routed tasks', 'all'), ...data.studies.map((item) =>
    new Option((item.published ? 'Published · ' : '') +
      (item.refine ? 'Phase 9 · Refine' : item.repair ? 'Phase 8 · Repair' : item.pilot ? 'Coding pilot' : item.coding ? 'Coding' : item.previous ? 'Verified' : item.fixed ? 'Adaptive' : 'Fixed') + ' · ' +
      item.summary.runs + ' tasks · ' +
      (item.repair ? new Date(item.timestamp).toLocaleDateString(undefined, {month: 'short', day: 'numeric', year: 'numeric'}) : date(item.timestamp)), item.id)))
  if (data.studies.some((item) => item.id === choice)) select.value = choice
  else if (!latest && !choice && data.studies.some((item) => item.published)) select.value = data.studies.find((s) => s.published).id
  showStudy()
}
$('routeStudy').onchange = showStudy
function showAdaptiveHistory(data, study) {
  const profile = study?.history || data.history
  const title = study?.history ? 'Frozen routing history' : 'Live routing history'
  $('adaptiveDetails').querySelector('summary').textContent = title + ' · ' +
    format(profile.calibration) + ' calibration tasks · ' + format(profile.prior + profile.custom) + ' prior tasks'
  const cell = (v) => {
    if (!v) return '—'
    const ready = v.n >= profile.minimum
    return format(v.wins) + '/' + format(v.n) + ' · ' +
      (ready ? 'est. <b class="' + (v.estimate >= profile.target ? 'meets-target' : '') + '">' +
        percent(v.estimate) + '</b>' : 'Limited data')
  }
  const groups = Object.entries(profile.cells).sort(([a], [b]) => a.localeCompare(b))
  html('adaptiveHistory', (groups.length
    ? wrapTable(['Task type', 'Qwen 0.6B', 'Qwen 4B'], groups.map(([family, m]) =>
      tr([esc(data.families[family]), cell(m.small), cell(m.large)]))) +
      '<p class="note">Each cell shows verified exact matches per attempt and a smoothed estimate. ' +
      'The estimate adds one success and one failure to reduce overconfidence. The target is ' +
      percent(profile.target) + ' with at least ' + profile.minimum +
      ' attempts. The router keeps up to ' + profile.window + ' observations per model and task type. ' +
      'Checked arithmetic and Python traces can still try a local model. Held-out tasks never train the router.</p>'
    : '<p class="note">Automatic routing applies until enough scored local attempts are available. ' +
      'Compare a task with a reference or run <code>ecoagent.cmd codex-calibrate</code> locally.</p>'))
}

function policyScores(study, accuracy) {
  const s = study.summary
  const { prior, current, control } = comparisonPolicies(study)
  const card = (name, score, policy) =>
    '<div><span>' + name + ' accuracy</span><strong>' + accuracy(score) + '</strong><small>' +
    (policy ? format(policy.local_input + policy.local_output) + ' Qwen tokens · ' +
      format(policy.retries) + (policy.retries === 1 ? ' escalation' : ' escalations') :
      study.coding && !study.repair ? 'Shared with Phase 6' : 'Independent baseline') + '</small></div>'
  const delta = s.correct - control.correct
  const extra = s.savings.after - control.savings.after
  const reduction = control.savings.after && extra ? ' (' + percent(Math.abs(extra) / control.savings.after) + ')' : ''
  const cards = '<div class="policy-scores">' + card('Codex', s.baseline_correct) + card(prior, control.correct, control) +
    card(current, s.correct, s) + '</div>'
  if (study.coding) {
    const local = s.mix.small + s.mix.large
    const accepted = study.rows.filter((r) => r.final !== 'codex' && r.correct).length
    const saved = study.repair ? '<div class="repair-impact"><div><span>Codex tokens saved vs ' + prior.replace(' ', '&nbsp;') + '</span><b>' +
      format(extra ? -extra : 0) + reduction + '</b></div><div><span>Additional local completions</span><b>' +
      format(control.mix.codex - s.mix.codex) + '</b></div><div><span>Change in tasks passed</span><b>' +
      (delta > 0 ? '+' : '') + format(delta) + '</b></div></div>' : ''
    return cards + saved + '<p class="policy-change"><b>Qwen completed ' + local + ' of ' + s.runs +
      ' tasks locally (' + percent(local / s.runs) + ').</b> ' +
      (local ? accepted + ' of those passed all checks. ' : '') +
      'Codex handled ' + s.mix.codex + ' tasks.</p>' +
      '<div class="coding-mix" aria-hidden="true">' + ['small', 'large', 'codex'].map((model) =>
        '<i class="route-' + model + '" style="width:' + (100 * s.mix[model] / s.runs) + '%"></i>').join('') + '</div>'
  }
  return cards + '<p class="policy-change">Compared with ' + prior + ', ' +
    current + ' changed ' + format(study.changes) + ' initial choices, ' +
    (delta ? 'got ' + format(Math.abs(delta)) + (delta > 0 ? ' more' : ' fewer') + ' answers right' :
      'matched its score') + ' and used ' + (extra ? format(Math.abs(extra)) +
      (extra > 0 ? ' more' : ' fewer') : 'the same number of') + ' Codex tokens' + reduction + '.</p>'
}

function showTaskGroups(study, families) {
  const codingTypes = {
    'py-ops': 'Python · Scheduling', 'py-logs': 'Python · Logs and paths',
    'py-series': 'Python · Telemetry', 'sql-queue': 'SQLite · Queues',
    'sql-service': 'SQLite · Service metrics', 'sql-analysis': 'SQLite · Analytics',
    'py-commerce': 'Python · Commerce', 'py-text': 'Python · Parsing',
    'py-sequences': 'Python · Collections', 'sql-catalog': 'SQLite · Catalog',
    'sql-metrics': 'SQLite · Reporting', 'sql-logistics': 'SQLite · Logistics',
    'py-numeric': 'Python · Resource metrics', 'py-data': 'Python · Data handling',
    'py-logic': 'Python · Logic and fixes', 'sql-filter': 'SQLite · Filters',
    'sql-group': 'SQLite · Aggregates', 'sql-analytics': 'SQLite · Joins and analytics'
  }
  const { prior, current, key, control } = comparisonPolicies(study)
  $('routeGroups').hidden = !control
  if (!control) return
  const grouped = new Map()
  for (const r of study.rows) {
    const key = r.group || r.family
    if (!grouped.has(key)) grouped.set(key, [])
    grouped.get(key).push(r)
  }
  const misses = study.rows.filter((r) => !r.correct).map((r) => esc(r.label || 'Task ' + r.task))
  const scores = [...grouped].map(([group, rows]) => {
    const score = (fn) => rows.filter(fn).length + '/' + rows.length
    const sum = (fn) => rows.reduce((n, r) => n + fn(r), 0)
    const before = sum((r) => r.baseline_tokens)
    const used = sum((r) => r.provider_tokens)
    const delta = before - used
    const saving = !before ? '—' : delta && Math.abs(delta / before) < 0.0005
      ? format(Math.abs(delta)) + (delta > 0 ? ' fewer tokens' : ' extra tokens') : percent(delta / before)
    const label = study.coding ? codingTypes[group] : study.previous && group === 'trace' ? 'Python traces' : families[group]
    return tr([esc(label), score((r) => r.baseline_correct), score((r) => r[key].correct),
      score((r) => r.correct), ...(study.coding ? [score((r) => r.final !== 'codex')] : []), format(used), saving])
  })
  const labels = ['Task type', 'Codex', prior, current, ...(study.coding ? ['Local'] : []), current + ' Codex tokens', 'Saved vs Codex']
  let detail = ''
  if (study.coding) {
    const local = ['small', 'large'].map((model) => {
      const tries = study.rows.flatMap((r) => r.attempts.filter((a) => a.model === model))
      const total = (key) => format(tries.reduce((sum, a) => sum + a[key], 0))
      const accepted = study.rows.filter((r) => r.final === model)
      return tr([routeNames[model], format(tries.length), format(accepted.length),
        format(accepted.filter((r) => r.correct).length), total('input'), total('output')])
    })
    detail = wrapTable(['Local model', 'Attempts', 'Accepted', 'Passed all cases', 'Input tokens', 'Output tokens'], local)
  }
  let regressionTable = ''
  if (study.refine) {
    const gained = study.rows.filter((r) => r.correct && !r.previous.correct)
    const lost = study.rows.filter((r) => !r.correct && r.previous.correct)
    const names = (items) => items.length ? items.map((r) => esc(r.label || 'Task ' + r.task)).join(', ') : 'None'
    detail += '<p class="note"><b>New passes vs Phase 8</b> · ' + names(gained) +
      '<br><b>New misses vs Phase 8</b> · ' + names(lost) + '</p>'
    const replay = routingData.regressions || []
    if (replay.length) {
      const rows = replay.map((r) => tr([esc(r.name), esc(routeNames[r.model] || r.model),
        format(r.checks), format(r.hidden), format(r.calls), r.correct ? 'Passed' : 'Failed']))
      regressionTable = '<h3>Phase 8 regression checks</h3>' +
        '<p class="note">The published replay is separate from the unseen scores and token totals.</p>' +
        wrapTable(['Earlier miss', 'Local model', 'Routing cases', 'Reserved cases', 'Codex calls', 'Phase 9'], rows)
    }
  }
  html('routeGroupStats', wrapTable(labels, scores) + detail +
    '<p class="note">' + (misses.length ? current + ' missed the reference on ' + misses.join(', ') + '.' :
      (study.coding ? 'All ' + current + ' answers passed the routing and held-out checks.' :
        'All ' + current + ' answers matched the references.')) + '</p>' + regressionTable)
}

function verifiedChecks(study) {
  if (!study?.previous) return ''
  if (study.coding) {
    const { rows, summary: s } = study
    const total = (field) => rows.reduce((n, r) => n + r.previous[field], 0)
    const unchanged = rows.filter((r) => r.previous.revision === 'unchanged').length
    const revised = rows.filter((r) => r.previous.revision === 'rechecked').length
    const reuse = unchanged || revised ? '<p class="note">Revised study · ' + unchanged +
      ' original decisions retained, ' + revised + ' rechecked with fresh calls against the original controls.</p>' : ''
    const accounting = study.repair
      ? 'Both policies share the initial drafts and any common fallback. Each Codex control runs independently. '
      : 'Phase 6 sent every task directly to Codex. Both controls share the same call per task. '
    const gains = rows.filter((r) => r.previous.final === 'codex' && r.final !== 'codex')
    const revisedCount = gains.filter((r) => r.attempts.some((a) => study.refine ? a.refine : a.repair)).length
    const { current } = comparisonPolicies(study)
    let sensitivity = ''
    if (study.repair && rows.length > 2) {
      const ordered = [...rows].sort((a, b) => a.baseline_tokens - b.baseline_tokens)
      const largest = ordered.at(-1)
      const other = s.savings.before - largest.baseline_tokens
      if (other && largest.baseline_tokens > 5 * ordered[Math.floor(ordered.length / 2)].baseline_tokens) {
        const fraction = 1 - (s.savings.after - largest.provider_tokens) / other
        sensitivity = '<p class="note">The largest Codex control, ' + esc(largest.label) + ', used ' +
          format(largest.baseline_tokens) + ' tokens and is included above. Excluding that task, ' + current + ' used ' +
          percent(Math.abs(fraction)) + (fraction >= 0 ? ' fewer' : ' more') + ' Codex tokens than the control.</p>'
      }
    }
    const resolved = study.repair && gains.length ? '<p class="note">Of the additional local completions, ' + format(revisedCount) +
      ' used a new revision and ' + format(gains.length - revisedCount) + ' passed local verification without another model call.</p>' : ''
    return resolved + '<p class="note verified-counts">Accuracy requires every case to pass. ' +
      format(total('checks')) + ' cases guided routing and ' + format(total('hidden')) +
      ' were reserved for scoring. Qwen used ' + format(s.local_input) + ' input and ' +
      format(s.local_output) + ' output tokens, including retries.</p>' +
      '<p class="note">' + accounting +
      'The comparison includes ' + format(study.used) + ' Codex tokens across ' +
      format(study.calls) + ' calls.</p>' + reuse + sensitivity
  }
  const checks = study.rows.filter((r) => r.attempts.length)
  const count = (key) => checks.filter((r) => r.attempts.some((a) => a.model === key)).length
  const passed = checks.filter((r) => r.final !== 'codex').length
  return '<p class="note verified-counts">Static checks answered ' + format(study.summary.mix.static) +
    ' tasks without a model call. Qwen made ' + format(count('small')) + ' small-model and ' +
    format(count('large')) + ' large-model attempts. ' + format(passed) + ' of ' + format(checks.length) +
    ' tasks tried on Qwen finished locally.</p>'
}

function showStudy() {
  const data = routingData
  const selected = data.studies.find((item) => item.id === $('routeStudy').value)
  const rows = selected?.rows || data.recent
  const { prior, current, key, control } = comparisonPolicies(selected)
  const customExport = !!selected?.previous
  $('publishedNotice').hidden = !selected?.published
  $('adaptiveDetails').hidden = !!selected?.published || !!selected?.coding
  $('routeExport').href = '/api/codex-routes.csv' + (customExport ? '?batch=' + encodeURIComponent(selected.id) : '')
  $('routeExport').download = selected?.refine ? 'EcoAgent-refine.csv' : selected?.repair ? 'EcoAgent-repair.csv' : selected?.coding ? 'EcoAgent-coding.csv' : customExport ? 'EcoAgent-verified.csv' : 'EcoAgent-routing.csv'
  $('routeExport').lastChild.textContent = customExport ? 'Study CSV' : 'Routing CSV'
  showAdaptiveHistory(data, selected)
  showTaskGroups(selected, data.families)
  const s = selected?.summary || data.summary, pair = s.savings
  const mix = pair ? s.comparison_mix : s.mix
  const n = pair ? s.comparisons : s.runs
  const distribution = Object.entries(mix).filter(([k, v]) => k !== 'static' || v).map(([key, value]) =>
    '<span><i class="route-' + key + '"></i>' + routeNames[key] + ' <b>' + format(value) + '</b></span>').join('')
  const scale = pair ? Math.max(pair.before, pair.after, control?.savings.after || 0, 1) : 1
  const bar = (name, count, style) =>
    '<div class="cli-bar"><span>' + name + '</span><div><b class="' + style + '" style="width:' +
      (100 * count / scale) + '%"></b></div><strong>' + format(count) + '</strong></div>'
  const accuracy = (value) => s.scored ? format(value) + '/' + format(s.scored) + ' · ' + percent(value / s.scored) : 'Unscored'
  const panel = pair ? '<div class="cli-compare"><div class="cli-delta' + (pair.saved < 0 ? ' increase' : '') +
    '"><div><strong>' + (pair.fraction == null ? '—' : percent(Math.abs(pair.fraction))) + '</strong> ' +
    (pair.saved < 0 ? 'more' : pair.saved ? 'fewer' : 'change in') + ' Codex tokens</div>' +
    '<b>' + format(Math.abs(pair.saved)) + (pair.saved < 0 ? ' additional tokens' : ' tokens saved') + '</b>' +
    '<p class="note">' + (control ? format(n) + ' of ' + format(selected.size) +
    (selected.repair ? ' unseen tasks · ' : selected.coding ? ' coding tasks · ' : ' held-out tasks · ') +
    (n === selected.size ? 'Complete' : 'Partial') : format(n) + ' matched ' + (n === 1 ? 'task' : 'tasks') +
    ' · ' + format(s.retries) + (s.retries === 1 ? ' escalation' : ' escalations')) +
    '</p></div><div class="cli-bars">' + bar('Codex only', pair.before, 'cli-base') +
    (control ? bar(prior, control.savings.after, 'cli-fixed') : '') +
    bar(current, pair.after, 'cli-input') +
    '<p class="note">Codex input + output, including provider-cached tokens</p></div></div>' +
    (control ? policyScores(selected, accuracy) :
    '<div class="cli-breakdown"><div>Codex accuracy<b>' + accuracy(s.baseline_correct) + '</b></div>' +
    '<div>Routed accuracy<b>' + accuracy(s.correct) + '</b></div>' +
    '<div>Local input tokens<b>' + format(s.local_input) + '</b></div>' +
    '<div>Local output tokens<b>' + format(s.local_output) + '</b></div></div>')
    : '<p class="cli-empty">Choose Route → Compare routing to compare a fresh Codex answer with the routed answer. Add a reference to score accuracy.</p>'
  html('routingStats', panel + (n ? '<div class="route-mix"><strong>' + (control ? current + ' answers' : 'Final route') +
    '</strong>' + distribution + '</div>' : '') + verifiedChecks(selected) +
    (selected?.coding ? '' : control ? '<p class="note">Exact matches on short answers. ' + current + ' used ' + format(s.local_input) +
    ' input and ' + format(s.local_output) + ' output tokens on Qwen. Identical routed calls were shared. ' +
    'This study used ' + format(selected.used) + ' Codex tokens across ' + format(selected.calls) + ' calls.</p>' :
    pair ? '<p class="note">Completed comparisons only. Accuracy covers ' + format(s.scored) +
    ' tasks scored by exact match or functional checks. Local counts include retries. Both sides used ' + format(pair.before + pair.after) +
    ' Codex tokens in total.</p>' : ''))
  $('routingDetails').hidden = !rows.length
  $('routingDetails').querySelector('summary').textContent = (selected ? 'Study decisions' : 'Recent routing decisions') +
    ' · ' + format(rows.length) + (rows.length === 1 ? ' routed task' : ' routed tasks')
  html('routingHistory', wrapTable(['Task', ...(control ? [prior + ' path'] : []), control ? current + ' path' : 'Model path',
    'Local tokens', 'Baseline', 'Routed Codex', selected?.coding ? 'Tests passed¹' : 'Correct¹'],
    rows.map((r) => tr([r.task ? esc(r.label || 'Task ' + r.task) : esc(date(r.timestamp)),
      ...(control ? [esc(routePath(r[key]))] : []),
      '<details><summary>' + esc(routePath(r)) + '</summary><p class="note">' + esc(r.reason) +
      (r.attempts || []).map((a) => a.issue ? '<br>' + routeNames[a.model] + ' · ' + esc(a.issue) : '').join('') +
      '</p></details>', format(r.local_output == null ? null : r.local_input + r.local_output),
      format(r.baseline_tokens), format(r.provider_tokens),
      r.correct == null ? '—' : routeMark(r.baseline_correct) + ' → ' +
        (control ? routeMark(r[key].correct) + ' → ' : '') + routeMark(r.correct)]))) +
    '<p class="note">¹ Codex only → ' + (control ? prior + ' → ' + current + '. Local and routed counts are for ' + current : 'routed') +
    '. Select a path to see the decision. ' + (customExport ? 'Study CSV includes all three policies.' :
      'Routing CSV includes all completed routes.') + '</p>')
}

function showRouteAnswer({ routing: r, answer, error, baseline, comparison }) {
  $('codexResult').hidden = false
  const feedback = r.attempts.filter((a) => a.issue).map((a) =>
    '<p class="note">' + routeNames[a.model] + ' · ' + esc(a.issue) + '</p>').join('')
  const scored = r.correct == null ? '' : '<p>' + (codingModes.includes(r.policy) ? 'Functional checks' : 'Exact match') +
    ' · ' + (baseline ? 'Codex ' + routeMark(r.baseline_correct) + ' → ' : '') + 'Routed ' + routeMark(r.correct) + '</p>'
  const failed = codingModes.includes(r.policy) && !r.correct
  html('codexResult', '<div class="between"><h2>' + icon('git-fork') + esc(routePath(r)) +
    '</h2><span class="cli-tag ' + (failed ? 'failed' : 'ok') + '">' +
    (failed ? 'Checks failed' : r.final === 'codex' ? 'Provider' : 'Local answer') +
    '</span></div><p class="note">' + esc(r.reason) + '</p>' + feedback +
    '<div class="answer">' + esc(answer) + '</div>' +
    (baseline ? '<details><summary>Codex baseline · ' + format(r.baseline_tokens) +
      ' tokens</summary><div class="answer">' + esc(baseline.answer) + '</div></details>' : '') +
    metrics([['Local input', format(r.local_input)], ['Local output', format(r.local_output)],
      ['Routed Codex', format(r.provider_tokens)], comparison
        ? [comparison.saved < 0 ? 'Extra Codex tokens' : 'Codex tokens saved', format(Math.abs(comparison.saved))]
        : ['Elapsed', format(r.duration_ms / 1000, 2) + ' s']]) + scored +
    (error ? '<p class="warn">' + esc(error) + '</p>' : ''))
}

function showCodexReport(report) {
  codexInstalled = report.installed
  $('cliState').textContent = codexInstalled ? 'CLI detected' : 'CLI unavailable'
  $('cliState').classList.toggle('available', codexInstalled)
  html('codexSummary', usageBreakdown(report.totals))
  loadSavings(report.comparisons)
  loadOptimization(report.optimization)
  showRouting(report.routing)
  if (!codexInstalled && !busy && $('routeOptions').hidden) codexStatus('Codex CLI was not found on PATH. Install it and restart EcoAgent.', true)
  const headers = ['Started', 'Source', 'Status', 'Input', 'Cached', 'Output', 'Reasoning', 'Total', 'Time']
  const scroll = $('codexRows').querySelector('.scroll')?.scrollLeft ?? 0
  html('codexRows', report.rows.length
    ? wrapTable(
      headers,
      report.rows.map((r) => tr([
        esc(date(r.timestamp)), (r.source === 'terminal' ? 'Terminal' : 'Dashboard') +
          (r.mode ? ' · ' + ({rag: 'RAG', optimized: 'Optimized', 'route-baseline': 'Baseline', 'route-codex': 'Routed'}[r.mode] || 'Standard') : '') +
          (r.pair_id && !r.paired ? ' · unpaired' : ''),
        '<span class="cli-tag' + (r.status === 'completed' ? ' ok' : '') + '">' + esc(r.status) + '</span>' +
          (r.reported_turns && r.reported_turns < r.turns ? ' · partial' : ''),
        format(r.input_tokens), format(r.cached_input_tokens), format(r.output_tokens),
        format(r.reasoning_output_tokens), '<b>' + format(r.total_tokens) + '</b>',
        format(r.duration_ms / 1000, 2) + ' s'
      ])))
    : '<p class="cli-empty">Run a task here or from PowerShell to see token counts.</p>')
  $('codexRows').querySelectorAll('td').forEach((cell) => { cell.dataset.label = headers[cell.cellIndex] })
  if (scroll && report.rows.length) $('codexRows').querySelector('.scroll').scrollLeft = scroll
  refreshCodexControls()
}

function codexStatus(message, error = false) {
  $('codexStatus').textContent = message
  $('codexStatus').classList.toggle('warn', error)
  $('codexStatus').hidden = !message
}

async function loadCodex() {
  const id = ++codexRefreshId
  try {
    const report = await get('codex')
    if (id === codexRefreshId) showCodexReport(report)
  } catch {
    if (id === codexRefreshId) codexStatus('Could not load Codex usage. Check the server and refresh.', true)
  }
}

function showCodexResult({ run, answer, error, baseline, comparison, rag, cache }) {
  $('codexResult').hidden = false
  if (cache) {
    html('codexResult', '<div class="between"><h2>' + icon('database') + 'Local answer</h2><span class="cli-tag ok">' +
      esc(cache.kind) + ' hit</span></div><div class="answer">' + esc(answer) + '</div>' +
      '<p class="cli-outcome">No provider call · 0 new tokens</p><p class="note">' +
      (cache.kind === 'semantic' ? 'Similarity ' + percent(cache.similarity) + ' · ' : '') +
      'Original answer used ' + format(cache.reference_tokens) + ' tokens. A fresh repeat was not measured.</p>')
    return
  }
  const title = run.mode === 'optimized' ? 'Optimized response' : run.mode === 'rag' ? 'Code RAG response' : 'Codex response'
  html('codexResult',
    '<div class="between"><h2>' + icon('message-square') + title + '</h2>' +
    '<span class="note">' + format(run.duration_ms / 1000, 2) + ' s · ' + esc(run.status) + '</span></div>' +
    (answer ? '<div class="answer">' + esc(answer) + '</div>' : '') +
    (run.cache_status ? '<p class="note">Local answer cache · ' + esc(run.cache_status) + '</p>' : '') +
    (rag ? '<details><summary>Code RAG response · ' + format(rag.run.total_tokens) +
      ' tokens</summary><div class="answer">' + esc(rag.answer) + '</div></details>' : '') +
    (baseline ? '<details><summary>Standard response · ' + format(baseline.run.total_tokens) +
      ' tokens</summary><div class="answer">' + esc(baseline.answer) + '</div></details>' : '') +
    (comparison ? '<p class="cli-outcome">' + format(comparison.before) + ' → ' + format(comparison.after) +
      ' tokens · ' + format(Math.abs(comparison.saved)) + (comparison.saved < 0 ? ' more' : ' saved') + '</p>' : '') +
    (error ? '<p class="warn">' + esc(error) + '</p>' : '') +
    metrics([['Input', format(run.input_tokens)], ['Cached input', format(run.cached_input_tokens)],
      ['Output', format(run.output_tokens)], ['Total tokens', format(run.total_tokens)]]) +
    '<p class="note">' + (run.total_tokens == null ? 'Codex did not return token usage for this run.'
      : 'Reasoning output · ' + format(run.reasoning_output_tokens) + ' tokens. ' +
        (run.reported_turns < run.turns ? 'Partial usage. Some turns had no counters.' : '')) + '</p>')
}

$('codexPrompt').oninput = () => {
  $('routeReference').value = ''
  $('codexContext').hidden = true
  $('codexContext').replaceChildren()
  refreshCodexControls()
}
$('codingChecks').oninput = refreshCodexControls
function codingExample(prompt, checks) {
  $('codingChecks').value = JSON.stringify(checks, null, 2)
  $('codexPrompt').value = prompt
  $('codexPrompt').oninput()
  $('codexPrompt').focus()
}
$('pythonExample').onclick = () => {
  if (cliMode().endsWith('refine')) {
    return codingExample('Return the largest absolute sensor value or 0 for an empty list.',
      {language: 'python', cases: [[{samples: [-8, 3]}, 8], [{samples: []}, 0], [{samples: [0]}, 0], [{samples: [4, -6, 10]}, 10]]})
  }
  if (cliMode().endsWith('repair')) {
    return codingExample('Implement the first entry of a queue represented by a list. Return None when no entry is available.',
      {language: 'python', cases: [[{queue: [3, 5, 2]}, 3], [{queue: []}, null], [{queue: [0]}, 0], [{queue: [4, 6]}, 4]]})
  }
  codingExample('Implement a Python expression for the number of free slots. Subtract busy from capacity and clamp at zero.',
    {language: 'python', cases: [[{capacity: 8, busy: 5}, 3], [{capacity: 4, busy: 7}, 0], [{capacity: 0, busy: 0}, 0]]})
}
$('sqlExample').onclick = () => codingExample(
  'Write a SQLite query listing the names of jobs with status pending. Sort by name.',
  {language: 'sqlite', schema: {jobs: {name: 'TEXT', status: 'TEXT'}}, cases: [
    [{jobs: [['sync', 'pending'], ['load', 'done'], ['index', 'pending']]}, [['index'], ['sync']]],
    [{jobs: [['check', 'done']]}, []]]})
cliModes.forEach((input) => { input.onchange = refreshCodexControls })
$('cliCache').onchange = $('cliTriple').onchange = refreshCodexControls
$('routeMode').onchange = () => {
  codexStatus('')
  refreshCodexControls()
}
$('codexPrompt').onkeydown = (e) => {
  if ((e.ctrlKey || e.metaKey) && e.key === 'Enter' && !busy) {
    e.preventDefault()
    $('codexRun').click()
  }
}
$('codexExample').onclick = () => {
  $('codexPrompt').value = 'How does EcoAgent decide whether both attempts fit the budget in affordable_pair? List the limits in 60 words or fewer.'
  $('codexPrompt').focus()
  $('codexPrompt').oninput()
}
$('copyCommand').onclick = async () => {
  await navigator.clipboard.writeText($('codexSample').textContent)
  toast('Command copied.')
}
$('codexRefresh').onclick = loadCodex
$('codexPreview').onclick = () => runCodex('preview')
$('codexRun').onclick = () => runCodex(cliMode())
async function runCodex(mode) {
  if (busy === 'codex') {
    codexStatus('Stopping Codex…')
    await get('stop', {})
    return
  }
  if (busy) return
  busy = 'codex'
  refreshControls()
  let pairId
  if (mode !== 'preview') {
    $('codexResult').hidden = true
    $('codexResult').replaceChildren()
  }
  $('codexContext').hidden = true
  codexStatus(mode === 'standard' ? 'Codex is working. Token counts arrive when the turn finishes.' :
    mode === 'preview' || $('routeOptions').hidden ? 'Searching local files…' : 'Choosing a model…')
  try {
    const request = { query: $('codexPrompt').value }
    if (codingModes.includes(mode)) {
      try { request.checks = JSON.parse($('codingChecks').value) }
      catch { throw new Error('The local checks need valid JSON. Load an example to see the format.') }
    }
    if (['compare-route', 'compare-adaptive', 'compare-verified'].includes(mode) && $('routeReference').value.trim()) {
      request.expected = $('routeReference').value.trim()
    }
    if (mode !== 'standard') request.mode = mode
    await stream('codex', request, (type, data) => {
      if (type === 'phase') codexStatus(data)
      if (type === 'result') {
        codexStatus('')
        if (data.context) showContext(data.context, mode === 'preview', data.compression)
        if (data.routing) showRouteAnswer(data)
        else if (data.run || data.cache) showCodexResult(data)
        if (data.comparison) pairId = data.run?.pair_id
      }
    })
  } catch (err) {
    codexStatus(err.message, true)
  } finally {
    busy = ''
    refreshControls()
    await loadCodex()
    if (pairId && comparisonData?.recent.some((p) => p.pair_id === pairId)) {
      $('cliPair').value = pairId
      showSavings()
    }
    if (pairId && optimizationData?.recent.some((p) => p.pair_id === pairId)) {
      $('optPair').value = pairId
      showOptimization()
    }
  }
}

async function navigate() {
  const page = ['benchmarks', 'history', 'codex'].includes(location.hash.slice(1)) ? location.hash.slice(1) : 'lab'
  clearInterval(codexTimer)
  document.querySelectorAll('main>section').forEach((s) => (s.hidden = s.id !== page))
  document.querySelectorAll('nav a').forEach((a) => a.classList.toggle('active', a.hash === '#' + page))
  if (page === 'history') await loadHistory()
  if (page === 'benchmarks') await loadReports()
  if (page === 'codex') {
    codexTimer = setInterval(() => {
      if (!document.hidden && busy !== 'codex') loadCodex()
    }, 5000)
    await loadCodex()
  }
  window.scrollTo(0, 0)
}
async function connect() {
  try {
    state = await get('state')
    if (!budget.tokens) {
      budget = { ...state.defaults, quality: state.router?.quality ?? state.defaults.quality }
      controls()
    }
    if (state.active?.job === 'benchmark' && !busy) {
      busy = 'external'
      progress(state.active)
    }
    if (busy === 'external') {
      if (!state.active) {
        busy = ''
        $('progress').hidden = true
        await loadReports()
      } else progress(state.active)
    }
    refreshControls()
    if (state.error) toast(state.error)
    else if (!state.ready || busy === 'external') setTimeout(connect, 1200)
  } catch {
    toast('Cannot reach EcoAgent. Start the local server and retry.')
    setTimeout(connect, 4000)
  }
}
window.addEventListener('hashchange', navigate)
window.addEventListener('unhandledrejection', (e) => toast(e.reason.message))
icons()
showMap()
connect()
navigate()
