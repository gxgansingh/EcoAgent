import koffi from 'koffi'
import { readFileSync, readdirSync } from 'node:fs'
import { setTimeout as sleep } from 'node:timers/promises'

export const carbonMg = (joules, intensity) => (joules == null ? null : (joules * intensity) / 3600)
export const pWhToJ = (pWh) => pWh * 3.6e-9

function check(status) {
  if (status !== 0) throw Error('Meter status 0x' + (status >>> 0).toString(16))
}

// The package already covers the cores and iGPU. Never sum the _Total instance.
function windowsPackage() {
  const lib = koffi.load('pdh.dll')
  const open = lib.func('int __stdcall PdhOpenQueryW(void *, uintptr_t, _Out_ void **)')
  const add = lib.func('int __stdcall PdhAddEnglishCounterW(void *, str16, uintptr_t, _Out_ void **)')
  const collect = lib.func('int __stdcall PdhCollectQueryData(void *)')
  const get = lib.func('int __stdcall PdhGetFormattedCounterValue(void *, uint32_t, void *, void *)')
  const close = lib.func('int __stdcall PdhCloseQuery(void *)')
  const query = [null],
    counter = [null],
    buf = Buffer.alloc(16)
  check(open(null, 0, query))
  check(add(query[0], '\\Energy Meter(RAPL_Package0_PKG)\\Energy', 0, counter))
  return {
    source: 'Windows RAPL package 0',
    close: () => close(query[0]),
    read() {
      check(collect(query[0]))
      check(get(counter[0], 0x200, null, buf)) // PDH_FMT_DOUBLE
      if (buf.readUInt32LE(0) > 1) throw Error('Invalid CPU sample')
      return pWhToJ(buf.readDoubleLE(8))
    }
  }
}

function linuxPackage() {
  const base = '/sys/class/powercap/'
  const dir = readdirSync(base).find((d) => /^(intel|amd)-rapl:0$/.test(d))
  if (!dir) throw Error('No package counter')
  const read = (file) => Number(readFileSync(base + dir + '/' + file, 'utf8')) / 1e6
  return { source: 'Linux RAPL package 0', read: () => read('energy_uj'), range: read('max_energy_range_uj') }
}

function nvidia() {
  const lib = koffi.load(process.platform === 'win32' ? 'nvml.dll' : 'libnvidia-ml.so.1')
  check(lib.func('int nvmlInit_v2()')())
  const handle = [null],
    val = [null]
  check(lib.func('int nvmlDeviceGetHandleByIndex_v2(uint32_t, _Out_ void **)')(0, handle))
  const close = lib.func('int nvmlShutdown()')
  try {
    // Field 186 is instantaneous GPU power. The cumulative counter updates too
    // slowly for short decodes on some laptop drivers. Integrate measured W.
    const getFields = lib.func('int nvmlDeviceGetFieldValues(void *, int, void *)')
    const field = Buffer.alloc(40)
    field.writeUInt32LE(186)
    const read = () => {
      check(getFields(handle[0], 1, field))
      check(field.readUInt32LE(28))
      if (field.readUInt32LE(24) !== 1) throw Error('Expected uint32 power')
      return field.readUInt32LE(32) / 1000
    }
    read()
    return { source: 'NVML instantaneous power', power: true, read, close }
  } catch {
    const readPower = lib.func('int nvmlDeviceGetPowerUsage(void *, _Out_ uint32_t *)')
    return {
      source: 'NVML averaged power',
      power: true,
      close,
      read() {
        check(readPower(handle[0], val))
        return Number(val[0]) / 1000
      }
    }
  }
}

export function counterDelta(sensor, start, end) {
  if (!sensor || !Number.isFinite(start) || !Number.isFinite(end)) return null
  const delta = end - start + (end < start && sensor.range ? sensor.range : 0)
  return delta > 0 ? delta : null
}

function probe(factory) {
  try {
    const sensor = factory()
    sensor.read()
    return sensor
  } catch (error) {
    return { source: null, error: error.message }
  }
}

function sample(sensor) {
  try {
    return sensor.read?.() ?? null
  } catch {
    return null
  }
}

export function createMeter(
  cpu = probe(process.platform === 'win32' ? windowsPackage : linuxPackage),
  gpu = probe(nvidia)
) {
  const sources = { cpu: cpu.source, gpu: gpu.source }
  return {
    sources,
    errors: { cpu: cpu.error, gpu: gpu.error },
    close() {
      cpu.close?.()
      gpu.close?.()
    },
    start() {
      const c0 = sample(cpu),
        g0 = sample(gpu)
      const t0 = performance.now()
      let samples = 1,
        last = t0,
        watts = g0,
        integral = 0,
        invalid = false
      const integrate = () => {
        const next = sample(gpu),
          now = performance.now()
        if (watts == null || next == null) invalid = true
        else integral += ((watts + next) * (now - last)) / 2000
        samples++
        watts = next
        last = now
      }
      const timer = gpu.power ? setInterval(integrate, 12) : null
      return (finish = false) => {
        if (finish) clearInterval(timer)
        const cpuJ = counterDelta(cpu, c0, sample(cpu))
        if (gpu.power) integrate()
        const gpuJ = gpu.power
          ? invalid || integral <= 0
            ? null
            : integral
          : counterDelta(gpu, g0, sample(gpu))
        const ms = performance.now() - t0
        return {
          ms,
          cpuJ,
          gpuJ,
          gpuSamples: samples,
          shortWindow: ms < (gpu.source === 'NVML averaged power' ? 1000 : 100),
          joules: cpuJ != null && gpuJ != null ? cpuJ + gpuJ : null,
          sources
        }
      }
    }
  }
}

export async function checkMeter(meter) {
  const end = meter.start()
  await sleep(600)
  return end(true)
}
