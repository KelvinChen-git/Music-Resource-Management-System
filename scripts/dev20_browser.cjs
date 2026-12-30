// Private A development drill. Credentials arrive on stdin and stay out of logs.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const { chromium } = require('../.local/a/mus075/tools/node_modules/playwright-core')
const cfg = JSON.parse(fs.readFileSync(0, 'utf8'))
assert(Number.isInteger(cfg.port) && cfg.port > 0 && cfg.port <= 65535)
const origin = 'http://127.0.0.1:' + cfg.port
const checks = []
let browser
let stage = 'launch'
async function main() {
  browser = await chromium.launch({ executablePath: cfg.browser, headless: true })
  const page = await browser.newPage({viewport:{width:1440,height:1000}})
  const issues = []
  page.setDefaultTimeout(12000)
  page.on('pageerror', () => issues.push('page error'))
  page.on('request', r => {
    const u = new URL(r.url())
    if (u.pathname.startsWith('/api/discovery/') && (u.origin !== origin ||
      !r.headers().authorization || [...u.searchParams.keys()].some(k => !['content_md5','content_sha256'].includes(k)))) {
      issues.push('unexpected request')
    }
  })
  stage = 'login'
  await page.goto(origin + '/music')
  const panel = page.locator('.discovery-panel')
  async function login(account) {
    await page.getByPlaceholder('Enter your email').fill(account.email)
    await page.getByPlaceholder('Enter your password').fill(account.password)
    await page.getByRole('button', {name:'Login', exact:true}).click()
    await panel.waitFor()
  }
  async function logout() {
    await page.getByRole('button',{name:'账户菜单',exact:true}).click()
    await page.getByText('退出登录',{exact:true}).click()
    await page.getByPlaceholder('Enter your email').waitFor()
    assert.equal(await page.locator('audio,.discovery-result').count(),0)
    assert(await page.evaluate(()=>!localStorage.getItem('token') && !sessionStorage.getItem('token')))
  }
  await login(cfg.reader)
  async function search(mode, omitted) {
    stage = mode
    await panel.getByLabel('音乐描述',{exact:true}).fill(cfg.text)
    await panel.getByLabel('检索方式',{exact:true}).selectOption(mode)
    const response = page.waitForResponse(r => r.url() === origin + '/api/discovery/search')
    await panel.getByRole('button',{name:'查找片段',exact:true}).click()
    const {data} = await (await response).json()
    assert.equal(data.engine_kind,'clap_identity')
    assert.equal(data.model_version,cfg.model)
    assert.equal(data.index_version,cfg.version)
    assert.equal(data.retrieval_mode,mode)
    const expected = cfg.orders[mode].filter(id => id !== omitted).slice(0,10)
    assert.deepEqual(data.results.map(r => r.track_id),expected)
    await page.waitForFunction(titles => {
      const rendered = [...document.querySelectorAll('.discovery-track strong')].map(n => n.textContent)
      return rendered.length === titles.length && titles.every((title, i) => title === rendered[i])
    },data.results.map(r => r.title))
    await panel.locator('.discovery-result').nth(9).waitFor()
    assert.deepEqual(await panel.locator('.discovery-track strong').allTextContents(),data.results.map(r => r.title))
    checks.push(mode + (omitted ? ' top ten refilled' : ' top ten'))
    return data.results
  }
  await search('whole_track')
  const rows = await search('segment')
  const row = rows[0]
  const index = row.segments.findIndex(s => s.start_ms > 0 && s.end_ms - s.start_ms >= 5000)
  assert(index >= 0)
  const clip = row.segments[index]
  const toggle = page.locator('.player .big-play')
  const audio = panel.locator('audio')
  const media = () => page.waitForResponse(r => r.url() === origin + row.preview_url)
  async function play() {
    stage = 'play'
    const response = media()
    await panel.locator('.discovery-result').first().locator('.discovery-clips button').nth(index).click()
    assert.equal((await response).status(),200)
    await page.waitForFunction(start => {
      const a = document.querySelector('.discovery-panel audio')
      return !a.paused && a.currentTime > start + .04
    },clip.start_ms / 1000)
    assert.equal(await page.locator('.player .now-title').innerText(),row.title)
    assert.equal(await page.locator('audio').evaluateAll(list => list.filter(a => !a.paused).length),1)
  }
  await play()
  checks.push('exclusive playback and footer title')
  stage = 'seek'
  const slider = page.getByRole('slider',{name:'播放进度',exact:true})
  const box = await slider.boundingBox()
  await slider.click({position:{x:box.width / 2,y:box.height / 2}})
  const midpoint = (clip.start_ms + clip.end_ms) / 2
  await page.waitForFunction(mid => Math.abs(document.querySelector('.discovery-panel audio').currentTime*1000-mid)<600,midpoint)
  checks.push('seek into clip')
  await toggle.click()
  assert(await audio.evaluate(a => a.paused))
  async function moderate(action) {
    const result = await page.request.post(origin + '/api/music-resources/' + row.track_id + '/' + action,
      {headers:{Authorization:'Bearer ' + cfg.admin},data:{},maxRedirects:0})
    assert.equal(result.status(),200)
    assert.equal((await result.json()).data,true)
  }
  stage = 'withdraw'
  await moderate('reject')
  try {
    const denied = media()
    await toggle.click()
    assert.equal((await denied).status(),404)
    await page.locator('.player-error').waitFor()
    assert(await audio.evaluate(a => a.paused && !a.getAttribute('src')))
    checks.push('withdrawn resume denied and audio released')
    await search('segment',row.track_id)
  } finally {
    await moderate('approve')
  }
  await search('segment')
  await play()
  checks.push('restored playback')
  if (cfg.sample) {
    stage = 'upload audio'
    const picker = page.waitForEvent('filechooser')
    await panel.getByRole('button',{name:'上传音频找相似'}).click()
    const searched = page.waitForResponse(r => r.url() === origin + '/api/discovery/search', {timeout:60000})
    await (await picker).setFiles({name:'private-example.wav', mimeType:'audio/wav',
                                   buffer:Buffer.from(cfg.sample.bytes, 'base64')})
    const response = await searched
    const source = response.request().postDataJSON().query
    assert.deepEqual(Object.keys(source).sort(),['kind','query_audio_id'])
    assert.equal(source.kind,'audio')
    const {data} = await response.json()
    assert.equal(data.results[0].track_id, cfg.sample.track)
    assert.equal(await panel.locator('.reference-title').innerText(),'private-example.wav')
    const preview = page.waitForResponse(r => r.url() === origin + data.results[0].preview_url)
    await panel.locator('.discovery-clips button').first().click()
    assert.equal((await preview).status(),200)
    await page.waitForFunction(()=>!document.querySelector('.discovery-panel audio').paused)
    assert.equal(await page.locator('.player .now-title').innerText(),data.results[0].title)
    checks.push('uploaded audio query and playback')
    await panel.getByText('返回文字搜索',{exact:true}).click()
    await search('segment')
  }
  if (cfg.references) {
    async function similar(button, mode, id) {
      const wait = page.waitForResponse(r => r.url() === origin + '/api/discovery/search')
      await button.click()
      const response = await wait
      const query = response.request().postDataJSON().query
      assert.deepEqual(query,{kind:'audio',reference_track_id:id ?? query.reference_track_id})
      const {data} = await response.json()
      assert.equal(data.retrieval_mode, mode)
      assert.deepEqual(data.results.map(r => r.track_id), cfg.references[query.reference_track_id][mode])
      await page.waitForFunction(title => document.querySelector('.discovery-track strong')?.textContent === title,
        data.results[0].title)
      return data.results[0]
    }
    stage = 'reference from search'
    const first = await similar(panel.locator('.find-similar').first(), 'segment', row.track_id)
    assert.equal(await panel.locator('.reference-title').innerText(), row.title)
    checks.push('segment reference ranking')
    stage = 'reference preview'
    const preview = page.waitForResponse(r => r.url() === origin + first.preview_url)
    await panel.locator('.discovery-clips button').first().click()
    assert.equal((await preview).status(),200)
    await page.waitForFunction(()=>!document.querySelector('.discovery-panel audio').paused)
    assert.equal(await page.locator('.player .now-title').innerText(),first.title)
    checks.push('reference preview and footer')
    stage = 'whole reference'
    await panel.getByLabel('检索方式',{exact:true}).selectOption('whole_track')
    await similar(panel.getByRole('button',{name:'查找相似歌曲'}),'whole_track',row.track_id)
    await panel.getByText('返回文字搜索',{exact:true}).click()
    assert.equal(await panel.getByLabel('音乐描述',{exact:true}).inputValue(),cfg.text)
    checks.push('whole reference and return to text')
    stage = 'reference from library'
    // The library lists the signed-in user's uploads. The reader owns no recordings.
    await logout()
    await login(cfg.owner)
    assert.equal(await panel.locator('.reference-title,.discovery-result').count(),0)
    assert.equal(await panel.getByLabel('音乐描述',{exact:true}).inputValue(),'')
    const song = page.locator('.album-title button').first()
    const title = await song.innerText()
    await song.click()
    await similar(page.getByRole('button',{name:'找相似',exact:true}),'segment')
    assert.equal(await panel.locator('.reference-title').innerText(),title)
    checks.push('library detail reference')
  }
  stage = 'logout'
  await logout()
  assert.deepEqual(issues,[])
  checks.push('logout cleared player, results and token')
  process.stdout.write(JSON.stringify({passed:true,checks}))
}
main().catch(e => {
  console.error(stage,e.name,e.stack?.split('\n').find(line => line.includes('dev20_browser.cjs:')))
  process.exitCode = 1
}).finally(async()=>{if(browser) await browser.close()})
