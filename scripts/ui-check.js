import { chromium } from 'playwright-core'
import assert from 'node:assert/strict'
import { mkdirSync } from 'node:fs'
mkdirSync('.qa', { recursive: true })
const browser = await chromium.launch({ headless: true, channel: process.env.CHROME_CHANNEL || 'chrome' })
try {
  const page = await browser.newPage({ viewport: { width: 1440, height: 960 } })
  const errors = []
  page.on('pageerror', (err) => errors.push(err.message))
  page.on('response', (res) => {
    if (res.status() >= 400) errors.push(res.status() + ' ' + res.url())
  })
  const base = 'http://127.0.0.1:' + (process.env.PORT || 4321)
  await page.goto(base)
  await page.waitForSelector('#run:enabled', { timeout: 120000 })
  await page.evaluate(() => document.fonts.ready)
  const snap = async (name) =>
    page.screenshot({ path: '.qa/' + name + '.png', fullPage: true, animations: 'disabled' })
  await snap('lab')
  for (const width of [390, 768, 1024, 1280]) {
    await page.setViewportSize({ width, height: 845 })
    assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
    if (width === 390) await snap('mobile')
  }
  await page.setViewportSize({ width: 1440, height: 960 })
  await page.click('a[href="#benchmarks"]')
  await page.waitForSelector('#report .plot')
  await snap('comparison')
  assert.match(await page.innerText('#report'), /Uncertainty versus the large model/)
  if ((await page.locator('#choose option').count()) > 1) await page.selectOption('#choose', { index: 1 })
  await page.selectOption('#choose', { index: 0 })
  const url = await page.getByText('GreenAgentBench.csv', { exact: true }).getAttribute('href')
  const csv = await page.request.get(base + url)
  assert(csv.ok() && (await csv.text()).startsWith('benchmark,pass'))
  await page.click('#newBench')
  await page.click('#close')
  await page.click('nav a[href="#lab"]')
  await page.click('#advanced')
  await page.click('#save')
  await page.click('#corpus')
  await page.click('#close')
  await page.click('[data-sample="2"]')
  await page.click('#run')
  await page.waitForSelector('#up')
  assert.match(await page.innerText('#result .tags'), /Retrieval/)
  const text = await page.innerText('#result .answer')
  console.log('RAG response', text)
  assert.match(text, /32/)
  await page.click('#up')
  await page.waitForSelector('#up.active')
  await page.click('#up')
  await page.waitForSelector('#up:not(.active)')
  await snap('result')
  await page.fill('#n-tokens', '1')
  await page.press('#n-tokens', 'Tab')
  await page.click('#run')
  await page.waitForSelector('#result .warn')
  assert.match(await page.innerText('#result .tags'), /Rejected/)
  await page.click('#reset')
  await page.click('nav a[href="#history"]')
  await page.waitForSelector('.recall')
  await page.locator('.recall').nth(1).click()
  assert.equal(await page.innerText('#result .answer'), text)
  for (const [index, expected] of [
    [0, 'Small LLM'],
    [1, 'Large LLM'],
    [3, 'Compression']
  ]) {
    await page.click('[data-sample="' + index + '"]')
    await page.click('#run')
    await page.waitForSelector('#result .tags')
    const tags = await page.innerText('#result .tags')
    console.log(tags, (await page.innerText('#result .answer')).slice(0, 100))
    assert.ok(tags.startsWith(expected), tags)
  }
  console.log('Desktop, mobile, report, export, retrieval, feedback, rejection and history passed.')
  assert.deepEqual(errors, [])
} finally {
  await browser.close()
}
