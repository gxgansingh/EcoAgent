import { execFileSync, spawn } from 'node:child_process'
import { join } from 'node:path'
import { root } from '../src/models.js'

// Native libraries on Windows read the process environment at launch.
if (
  process.platform === 'win32' &&
  !process.env.GGML_VK_VISIBLE_DEVICES &&
  (!process.env.ECO_BACKEND || process.env.ECO_BACKEND === 'vulkan')
) {
  try {
    const devices = JSON.parse(
      execFileSync(process.execPath, [join(root, 'src/vk-probe.js')], {
        encoding: 'utf8',
        windowsHide: true,
        timeout: 30000
      })
    )
    const idx = devices.findIndex((name) => /NVIDIA/i.test(name))
    if (idx >= 0) process.env.GGML_VK_VISIBLE_DEVICES = String(idx)
  } catch {
    /* The engine can fall back to CPU. */
  }
}
const child = spawn(process.execPath, process.argv.slice(2), { stdio: 'inherit', windowsHide: true })
child.on('exit', (code) => {
  process.exitCode = code ?? 1
})
