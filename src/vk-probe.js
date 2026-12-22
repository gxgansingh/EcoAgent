import { getLlama } from 'node-llama-cpp'
const llama = await getLlama({ gpu: 'vulkan', build: 'never', logLevel: 'error' })
console.log(JSON.stringify(await llama.getGpuDeviceNames()))
await llama.dispose()
