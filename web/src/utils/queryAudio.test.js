import test from 'node:test'
import assert from 'node:assert/strict'
import { audioForm, awaitAudio } from './queryAudio.js'

const receipt = { query_audio_id: '0326cd8f-034d-44e0-80c4-90da1ea0ffc6', status: 'queued' }
const immediate = async () => {}
const signal = new AbortController().signal

test('multipart does not transmit original filenames', () => {
  const file = new File(['abc'], 'personal-recording.WAV')
  assert.equal(audioForm(file).get('file').name, 'query.wav')
  for (const data of [{name:'x.wav',size:0},{name:'x.wav',size:10485761},{name:'x.aac',size:1}])
    assert.throws(()=>audioForm(data))
})

test('polling yields just the query id when ready', async () => {
  const states = ['queued','processing','ready']
  const read = async id => ({query_audio_id:id, status:states.shift()})
  assert.deepEqual(await awaitAudio(receipt, read, signal, immediate),
    {kind:'audio',query_audio_id:receipt.query_audio_id})
})

test('refuses wrong task, invalid status, bogus receipt and decoding failures', async () => {
  for (const task of [{...receipt, query_audio_id:'other'}, {...receipt, status:'unexpected'},
                      {...receipt, status:'failed',error_type:'invalid_duration'}]) {
    await assert.rejects(awaitAudio(receipt, async()=>task, signal, immediate))
  }
  await assert.rejects(awaitAudio({...receipt, query_audio_id:'../'}, async()=>{}, signal, immediate))
})

test('aborted or late polling never starts a search', async () => {
  const controller = new AbortController()
  const read = async () => {
    controller.abort()
    return {...receipt, status:'ready'}
  }
  await assert.rejects(awaitAudio(receipt, read, controller.signal, immediate), {name:'AbortError'})
  await assert.rejects(awaitAudio(receipt, async()=>receipt, signal, immediate), /超时/)
})
