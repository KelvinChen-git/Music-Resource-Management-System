// Private, loopback-only. No account, sample, result titles or request bodies in logs.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const tools = path.resolve(__dirname, '../.local/b/mus071')
const {chromium} = require(path.join(tools, 'tools/node_modules/playwright-core'))
const {reader, sample} = JSON.parse(fs.readFileSync(0, 'utf8'))
const origin = 'http://127.0.0.1:5174'
let stage = 'open'
let browser

async function main() {
  browser = await chromium.launch({executablePath: path.join(tools, 'chromium'),
    args: ['--no-zygote', '--single-process', '--disable-gpu', '--autoplay-policy=no-user-gesture-required']})
  const page = await browser.newPage({viewport: {width:1440, height:1000}})
  let errors = 0
  page.on('pageerror', () => ++errors)
  await page.goto(origin + '/music')
  stage = 'login'
  await page.getByPlaceholder('Enter your email').fill(reader.email)
  await page.getByPlaceholder('Enter your password').fill(reader.password)
  await page.getByRole('button', {name:'Login', exact:true}).click()
  const panel = page.locator('.discovery-panel')
  const search = () => page.waitForResponse(r => r.url() === origin + '/api/discovery/search', {timeout:60000})
  async function play(row) {
    const preview = page.waitForResponse(r => r.url() === origin + row.preview_url)
    await panel.locator('.discovery-clips button').first().click()
    assert.equal((await preview).status(), 200)
    await page.waitForFunction(() => !document.querySelector('.discovery-panel audio').paused)
    assert.equal(await page.locator('.player .now-title').innerText(), row.title)
  }
  stage = 'upload'
  const picker = page.waitForEvent('filechooser')
  await panel.getByRole('button', {name:'上传音频找相似'}).click()
  const uploaded = search()
  await (await picker).setFiles({name:'sample.wav', mimeType:'audio/wav', buffer:Buffer.from(sample.bytes,'base64')})
  const response = await uploaded
  assert.deepEqual(Object.keys(response.request().postDataJSON().query).sort(), ['kind','query_audio_id'])
  const [first] = (await response.json()).data.results
  assert.equal(first.track_id, sample.track)
  stage = 'upload playback'
  await play(first)
  stage = 'text'
  await panel.getByText('返回文字搜索',{exact:true}).click()
  await panel.getByLabel('音乐描述',{exact:true}).fill('acoustic strings')
  const text = search()
  await panel.getByRole('button',{name:'查找片段',exact:true}).click()
  const [source, other] = (await (await text).json()).data.results
  stage = 'library'
  const similar = search()
  await panel.locator('.find-similar').first().click()
  const ref = await similar
  assert.deepEqual(ref.request().postDataJSON().query, {kind:'audio', reference_track_id:source.track_id})
  const rows = (await ref.json()).data.results
  assert.deepEqual(rows.map(row => row.track_id), [other.track_id])
  stage = 'library playback'
  await page.waitForFunction(title => document.querySelector('.discovery-track strong')?.textContent === title,
    rows[0].title)
  await play(rows[0])
  assert.equal(errors, 0)
  console.log(JSON.stringify({uploadPlayback:true, libraryPlayback:true, pageErrors:errors}))
}
main().catch(() => {
  console.error('Failed browser step: ' + stage)
  process.exitCode = 1
}).finally(async () => { if (browser) await browser.close() })
