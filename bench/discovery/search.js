// k6, loopback only. The token comes from the child environment, never the CLI.
import http from 'k6/http'
import crypto from 'k6/crypto'
import { stable } from './stable.js'
import exec from 'k6/execution'
import { check } from 'k6'

const mode = __ENV.MODE
const rate = Number(__ENV.RPS)
const seconds = Number(__ENV.PROBE_SECONDS || 60)
const pins = JSON.parse(__ENV.PINS)
const scheduled = !!__ENV.PROBE_PLAN
const queries = scheduled ? JSON.parse(__ENV.PROBE_PLAN) : JSON.parse(open('./queries.example.json'))
if (![20, 60].includes(seconds) || !__ENV.SONORA_JWT || !['segment', 'whole_track'].includes(mode) ||
    ![0.25, 0.5, 1, 2, 5, 10, 20].includes(rate) || !queries.length ||
    Object.keys(pins).length !== 2) throw Error('Missing or invalid B probe inputs')

export const options = {
  scenarios: { probe: { executor: 'constant-arrival-rate', rate: rate * 4, timeUnit: '4s',
    duration: seconds + 's', preAllocatedVUs: 8, maxVUs: 8, gracefulStop: '12s' } },
  maxRedirects: 0
}

function valid(body) {
  const d = body.data
  if (body.code !== 200 || d.engine_kind !== 'clap_identity' ||
      d.index_version !== __ENV.INDEX_VERSION || d.model_version !== 'clap-A-fae3e9c0-identity-fulltext256-v1' ||
      d.retrieval_mode !== mode || !Array.isArray(d.results) || d.results.length !== 2 ||
      new Set(d.results.map(r => r.track_id)).size !== 2 ||
      !['query_encoding','retrieval','total'].every(k => Number.isFinite(d.timings_ms[k]) && d.timings_ms[k] >= 0)) return false
  return d.results.every(r => {
    const pin = pins[r.track_id]
    return typeof r.track_id === 'string' && pin && pin.sha === r.content_sha256 &&
      pin.duration === r.duration_ms && Number.isFinite(r.score) && Math.abs(r.score) <= 1.00001 &&
      Array.isArray(r.segments) && r.segments.length > 0 && r.segments.length <= 3 &&
      r.segments.every((s, i, clips) => Number.isInteger(s.start_ms) && Number.isInteger(s.end_ms) &&
        s.start_ms >= 0 && s.start_ms < s.end_ms && s.end_ms <= r.duration_ms &&
        !clips.slice(0, i).some(o => Math.max(o.start_ms, s.start_ms) < Math.min(o.end_ms, s.end_ms)))
  })
}

export default function () {
  const iteration = exec.scenario.iterationInTest
  const query = scheduled ? iteration : iteration % queries.length
  const payload = JSON.stringify({ query: {kind:'text', text:queries[query]}, retrieval_mode:mode, top_k:10 })
  const start = Date.now()
  const res = http.post('http://127.0.0.1:8081/api/discovery/search', payload, {
    headers:{Authorization:'Bearer ' + __ENV.SONORA_JWT, 'Content-Type':'application/json'}, timeout:'10s'
  })
  const ms = Date.now() - start
  let ok = false, stages = null, id = null, resultHash, ranks
  try {
    const body = res.json()
    if (body.data && /^[0-9a-f-]{36}$/.test(body.data.request_id)) id = body.data.request_id
    ok = res.status === 200 && valid(body)
    if (ok) stages = body.data.timings_ms
    if (ok && scheduled && __ENV.CAPTURE_RANKS === '1') {
      // Private run log only. Never include titles, preview links or user input.
      ranks = body.data.results.map(r => ({
        track_id:r.track_id, score:r.score, segments:r.segments.map(s => ({
          segment_id:s.segment_id, start_ms:s.start_ms, end_ms:s.end_ms, score:s.score
        }))
      }))
    }
    if (ok && scheduled) resultHash = crypto.sha256(stable(body.data.results), 'hex')
  } catch (_) { ok = false }
  check(res, {'valid real response': () => ok})
  console.log('SONORA ' + JSON.stringify({iteration,query,id,resultHash,ranks,status:res.status,ms,ok,stages,timeout:res.error_code===1050}))
}
