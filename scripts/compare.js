import { setTimeout as sleep } from 'node:timers/promises'
const base = 'http://127.0.0.1:' + (process.env.PORT || 4321) + '/api/'
for (let n = 0; n < 120; n++) {
  const state = await fetch(base + 'state')
    .then((r) => r.json())
    .catch(() => null)
  if (state?.ready) break
  if (state?.error) throw Error(state.error)
  await sleep(1000)
}
for (const calibrate of [false, true]) {
  const res = await fetch(base + 'benchmark', {
    method: 'POST',
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify({ calibrate, seed: 42, repeats: 3 })
  })
  if (!res.ok) throw Error(await res.text())
  let pending = ''
  for await (const chunk of res.body.pipeThrough(new TextDecoderStream())) {
    const lines = (pending + chunk).split('\n')
    pending = lines.pop()
    for (const line of lines) {
      const { type, data } = JSON.parse(line)
      if (type === 'error') throw Error(data)
      if (type === 'progress' && data.current % 100 === 0)
        console.log(data.phase, data.current, '/', data.total)
      if (type === 'report') {
        console.log(data.id, data.calibrated, data.routes, data.paired.large)
        console.table(
          data.summary.map(
            ({ policy, correct, accuracy, measured, joules, ms, short, limited, frontier }) => ({
              policy,
              correct,
              accuracy,
              measured,
              joules,
              ms,
              short,
              limited,
              frontier
            })
          )
        )
      }
    }
  }
}
