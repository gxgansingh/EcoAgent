import { execFile } from 'node:child_process'
import { setTimeout as sleep } from 'node:timers/promises'
const url = 'http://127.0.0.1:' + Number(process.env.PORT || 4321)
for (let n = 0; n < 60; n++) {
  const state = await fetch(url + '/api/state')
    .then((r) => r.json())
    .catch(() => null)
  if (state?.models?.small) {
    execFile('explorer.exe', [url], { windowsHide: true })
    break
  }
  await sleep(1000)
}
