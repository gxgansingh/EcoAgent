import { fileURLToPath } from 'node:url'
import { join } from 'node:path'
import { createHash } from 'node:crypto'
import { createReadStream, statSync } from 'node:fs'

export const root = fileURLToPath(new URL('../', import.meta.url))
export const models = {
  small: {
    name: 'Qwen3 0.6B',
    repo: 'unsloth/Qwen3-0.6B-GGUF',
    rev: '50968a4468ef4233ed78cd7c3de230dd1d61a56b',
    file: 'Qwen3-0.6B-Q4_K_M.gguf',
    bytes: 396705472,
    sha256: 'ac2d97712095a558e31573f62f466a3f9d93990898b0ec79d7c974c1780d524a'
  },
  large: {
    name: 'Qwen3 4B Instruct 2507',
    repo: 'unsloth/Qwen3-4B-Instruct-2507-GGUF',
    rev: 'a06e946bb6b655725eafa393f4a9745d460374c9',
    file: 'Qwen3-4B-Instruct-2507-Q4_K_M.gguf',
    bytes: 2497281120,
    sha256: '3605803b982cb64aead44f6c1b2ae36e3acdb41d8e46c8a94c6533bc4c67e597'
  }
}
export const modelPath = (model) => join(root, 'models', model.file)
export const installed = (model) =>
  statSync(modelPath(model), { throwIfNoEntry: false })?.size === model.bytes

export async function digest(path) {
  const hash = createHash('sha256')
  for await (const bytes of createReadStream(path)) hash.update(bytes)
  return hash.digest('hex')
}
export async function verify(model) {
  if (!installed(model) || (await digest(modelPath(model))) !== model.sha256)
    throw Error(
      'Missing or invalid model: ' + model.name + '. Verify the file before running npm run models.'
    )
}
