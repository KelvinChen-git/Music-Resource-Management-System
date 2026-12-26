// Real B integration. Authentication and media go through the browser; no route mocks.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { values: args } = require('node:util').parseArgs({options: {
  browser:{type:'string'}, 'playwright-module':{type:'string'}, output:{type:'string'}, index:{type:'string'}
}})
const root = path.resolve(__dirname, '../.local/b/mus069')
const out = path.resolve(args.output)
assert(out.startsWith(root + path.sep) && args.index)
for (let p = path.dirname(out); p !== path.dirname(p); p = path.dirname(p)) {
  assert(!fs.lstatSync(p).isSymbolicLink())
}
fs.mkdirSync(out, {mode:0o700})
const {chromium} = require(path.resolve(args['playwright-module']))
const users = JSON.parse(fs.readFileSync(path.join(root,'actors/credentials.json')))
const ledger = Object.values(JSON.parse(fs.readFileSync(path.join(root,'import.json'))))
const checks = [], network = [], errors = []
let browser, page
function check(label, valid) {
  checks.push({label, passed: !!valid})
  assert(valid, label)
}
async function login(actor) {
  const user = users[actor]
  assert.equal(user.email, 'mus069-'+actor+'@example.invalid')
  await page.getByPlaceholder('Enter your email').fill(user.email)
  await page.getByPlaceholder('Enter your password').fill(user.password)
  await page.getByRole('button',{name:'Login',exact:true}).click()
  await page.locator('.discovery-panel').waitFor()
}
async function logout() {
  await page.getByRole('button',{name:'账户菜单',exact:true}).click()
  await page.getByText('退出登录',{exact:true}).click()
  await page.getByPlaceholder('Enter your email').waitFor()
}
async function main() {
  browser = await chromium.launch({executablePath:args.browser,headless:true,args:[
    '--disable-dev-shm-usage','--no-zygote','--single-process','--disable-gpu',
    '--autoplay-policy=no-user-gesture-required']})
  page = await browser.newPage({viewport:{width:1440,height:1000}})
  page.setDefaultTimeout(16000)
  page.on('pageerror', e => errors.push(e.name))
  page.on('response', r => {
    const u = new URL(r.url())
    if (u.pathname.startsWith('/api/discovery/')) network.push({
      path:u.pathname, status:r.status(), bearer:!!r.request().headers().authorization,
      safe:[...u.searchParams.keys()].every(k=>['content_md5','content_sha256'].includes(k))
    })
  })
  await page.goto('http://127.0.0.1:5174/music')
  await login('reader')
  const panel = page.locator('.discovery-panel'), audio = panel.locator('audio')
  check('Sonora library', await page.locator('.hero').isVisible())
  async function search(mode) {
    await panel.getByLabel('音乐描述',{exact:true}).fill('gentle piano and acoustic strings')
    await panel.getByLabel('检索方式',{exact:true}).selectOption(mode)
    const response = page.waitForResponse(r=>new URL(r.url()).pathname==='/api/discovery/search')
    await panel.getByRole('button',{name:'查找片段',exact:true}).click()
    const {data} = await (await response).json()
    assert.equal(data.engine_kind, 'clap_identity')
    assert.equal(data.index_version, args.index)
    assert.equal(data.model_version, 'clap-A-fae3e9c0-identity-fulltext256-v1')
    assert.equal(data.retrieval_mode, mode)
    assert.deepEqual(data.results.map(x=>x.track_id).sort(),ledger.map(x=>x.music_id).sort())
    await panel.locator('.discovery-result').nth(1).waitFor()
    check(mode+' real titles and no fixture badge', !(await panel.locator('.fixture-notice').count())
      && (await panel.locator('.discovery-track strong').allTextContents()).join('|') === data.results.map(x=>x.title).join('|'))
    return data.results
  }
  const rows = await search('segment')
  async function play(i) {
    const row = rows[i], j = row.segments.findIndex(s=>s.start_ms>0)
    assert(j>=0)
    const clip = row.segments[j]
    const wait = page.waitForResponse(r=>new URL(r.url()).pathname==='/api/discovery/tracks/'+row.track_id+'/media')
    await panel.locator('.discovery-result').nth(i).locator('.discovery-clips button').nth(j).click()
    assert.equal((await wait).status(),200)
    await page.waitForFunction(start=>{
      const a = document.querySelector('.discovery-panel audio')
      return !a.paused && a.currentTime > start+.04
    },clip.start_ms/1000)
    const t = await audio.evaluate(a=>a.currentTime*1000)
    check('real seek and exclusive playback '+i, t>=clip.start_ms && t<Math.min(clip.end_ms,clip.start_ms+1800)
      && await page.locator('audio').evaluateAll(xs=>xs.filter(a=>!a.paused).length)===1
      && (await page.locator('.player .now-title').innerText())===row.title)
    return clip
  }
  await play(0)
  const toggle=page.locator('.player .big-play')
  await toggle.click()
  check('pause',await audio.evaluate(a=>a.paused))
  const media = page.waitForResponse(r=>new URL(r.url()).pathname.endsWith('/media'))
  await toggle.click()
  check('resume fetched fresh media',(await media).status()===200)
  await page.waitForFunction(()=>!document.querySelector('.discovery-panel audio').paused)
  const endClip = await play(1)
  await audio.evaluate(a=>{
    window.lastPosition=0
    a.addEventListener('timeupdate',()=>{window.lastPosition=Math.max(window.lastPosition,a.currentTime)})
    a.addEventListener('pause',()=>{window.lastPosition=Math.max(window.lastPosition,a.currentTime)})
  })
  await page.getByRole('slider',{name:'播放进度',exact:true}).evaluate(x=>{
    x.value='90';x.dispatchEvent(new Event('change',{bubbles:true}))
  })
  await page.waitForFunction(()=>{
    const a=document.querySelector('.discovery-panel audio')
    return a.paused&&!a.getAttribute('src')
  })
  const end = await page.evaluate(()=>window.lastPosition*1000)
  check('clip stops near indexed end and releases bytes',end>=endClip.end_ms-450 && end<=endClip.end_ms+300)
  await page.setViewportSize({width:390,height:844})
  check('390px viewport',await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1))
  await page.screenshot({path:path.join(out,'mobile.png'),fullPage:true})
  await page.setViewportSize({width:1440,height:1000})
  await page.screenshot({path:path.join(out,'desktop.png'),fullPage:true})
  await play(0)
  await toggle.click()
  // Parent holds the verified SQL identity and restores it even on browser failure.
  process.stdout.write('REVOKE '+rows[0].track_id+'\n')
  const input = require('node:readline').createInterface({input:process.stdin})
  try {
    const [line] = await require('node:events').once(input,'line',{signal:AbortSignal.timeout(10000)})
    assert.equal(line,'REVOKED')
    await toggle.click()
    await page.locator('.player-error').waitFor()
    check('resume reauthorized and denied',network.some(x=>x.status===404 && x.path.endsWith('/'+rows[0].track_id+'/media'))
      && await audio.evaluate(a=>a.paused&&!a.getAttribute('src')))
    process.stdout.write('RESTORE\n')
    const [ack] = await require('node:events').once(input,'line',{signal:AbortSignal.timeout(10000)})
    assert.equal(ack,'RESTORED')
  } finally {input.close()}
  await play(0)
  await logout()
  check('logout clears playback, results and token',await page.locator('audio,.discovery-result').count()===0
    && await page.evaluate(()=>!localStorage.getItem('token')&&!sessionStorage.getItem('token')))
  await login('owner')
  check('new account has no old results',await panel.locator('.discovery-result').count()===0)
  await search('whole_track')
  await logout()
  check('authenticated discovery with no token in URL',network.length>0&&network.every(x=>x.bearer&&x.safe))
  check('no page errors',errors.length===0)
}
main().then(()=>{process.exitCode=0}).catch(async e=>{
  process.exitCode=1
  console.error(e.name, e.message.slice(0,300))
  if(page) await page.screenshot({path:path.join(out,'failure.png')}).catch(()=>{})
}).finally(async()=>{
  fs.writeFileSync(path.join(out,'browser.json'),JSON.stringify({passed:process.exitCode===0,checks,network,errors},null,2),{mode:0o600})
  if(browser) await browser.close()
})
