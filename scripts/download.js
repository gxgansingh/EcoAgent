import { spawnSync } from 'node:child_process'
import { createReadStream, existsSync, mkdirSync, renameSync, statSync, unlinkSync } from 'node:fs'
import { createHash } from 'node:crypto'
import { join } from 'node:path'
import { models, modelPath, root } from '../src/models.js'

async function digest(file) {
  const hash = createHash('sha256')
  for await (const chunk of createReadStream(file)) hash.update(chunk)
  return hash.digest('hex')
}
mkdirSync(join(root, 'models'), { recursive: true })
for (const model of Object.values(models)) {
  const path = modelPath(model)
  const part = path + '.part'
  if (existsSync(path)) {
    if ((await digest(path)) !== model.sha256)
      throw Error('Unexpected contents in ' + path + '. Move the file aside before downloading again.')
  } else {
    console.log('Downloading', model.name, 'from', model.repo)
    if (statSync(part, { throwIfNoEntry: false })?.size !== model.bytes) {
      const result = spawnSync(
        process.platform === 'win32' ? 'curl.exe' : 'curl',
        [
          '-fLsS',
          '--retry',
          '4',
          '--connect-timeout',
          '30',
          '--speed-limit',
          '1024',
          '--speed-time',
          '90',
          '-C',
          '-',
          '-o',
          part,
          'https://huggingface.co/' + model.repo + '/resolve/' + model.rev + '/' + model.file
        ],
        { stdio: 'inherit' }
      )
      if (result.status !== 0)
        throw result.error ?? Error('Transfer interrupted. Run npm run models to resume.')
    }
    if ((await digest(part)) !== model.sha256) {
      unlinkSync(part)
      throw Error('Checksum failed for ' + model.file)
    }
    renameSync(part, path)
  }
  console.log('Verified SHA-256', model.file)
}
