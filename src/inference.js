import { getLlama, LlamaGrammarEvaluationState } from 'node-llama-cpp'
import { models, modelPath, verify } from './models.js'

export const contextSize = 4096

async function runtime() {
  const backend = process.env.ECO_BACKEND || (process.platform === 'win32' ? 'vulkan' : 'auto')
  const options = { build: 'never', logLevel: 'error', gpu: backend === 'cpu' ? false : backend }
  try {
    return await getLlama(options)
  } catch (err) {
    if (process.env.ECO_BACKEND) throw err
    return getLlama({ ...options, gpu: false })
  }
}

export async function loadEngine(onProgress = () => {}, keys = Object.keys(models)) {
  onProgress('Verifying model checksums')
  for (const key of keys) await verify(models[key])
  const llama = await runtime()
  const info = { backend: llama.gpu || 'CPU', devices: await llama.getGpuDeviceNames(), layers: {} }
  const formats = {
    number: await llama.createGrammar({ grammar: 'root ::= "-"? [0-9]+ ("." [0-9]+)?' }),
    choice: await llama.createGrammar({ grammar: 'root ::= [ABCD]' })
  }
  const pool = {}
  for (const key of keys) {
    onProgress('Loading ' + models[key].name)
    const model = await llama.loadModel({ modelPath: modelPath(models[key]), gpuLayers: 'auto' })
    const ctx = await model.createContext({ contextSize, sequences: 1, batchSize: 512 })
    pool[key] = { model, seq: ctx.getSequence() }
    info.layers[key] = model.gpuLayers
  }
  const engine = {
    info,
    tokenize(key, text) {
      return pool[key].model.tokenize(text, true)
    },
    async generate(key, tokens, maxOutput, stop, onText, format) {
      const { model, seq } = pool[key]
      await seq.clearHistory()
      const grammarEvaluationState = format
        ? new LlamaGrammarEvaluationState({ model, grammar: formats[format] })
        : undefined
      const output = []
      let reason = stop()
      if (!reason) {
        for await (const token of seq.evaluate(tokens, {
          temperature: 0,
          seed: 42,
          grammarEvaluationState
        })) {
          if (model.isEogToken(token)) break
          output.push(token)
          if (onText && (output.length === 1 || output.length % 5 === 0)) onText(model.detokenize(output))
          reason = stop()
          if (!reason && output.length >= maxOutput) reason = 'output'
          if (reason) break
        }
      }
      return { answer: model.detokenize(output).trim(), output: output.length, reason: reason || 'eos' }
    },
    async close() {
      for (const { model } of Object.values(pool)) await model.dispose()
      await llama.dispose()
    }
  }
  for (const key of keys) {
    onProgress('Warming ' + models[key].name)
    for (const size of [1, 9, 24, 50, 90]) {
      const prompt = chat(key, 'Reply concisely.', 'Count from 1 to 10.' + ' Warmup.'.repeat(size))
      await engine.generate(key, engine.tokenize(key, prompt), 8, () => null)
    }
  }
  return engine
}

const safe = (text) => text.replaceAll('<|', '< |').replaceAll('|>', '| >')
export function chat(model, system, message) {
  const prefix = '<|im_start|>system\n' + safe(system) + '<|im_end|>\n<|im_start|>user\n' + safe(message)
  return prefix + '<|im_end|>\n<|im_start|>assistant\n' + (model === 'small' ? '<think>\n\n</think>\n\n' : '')
}
