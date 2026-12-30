const idPattern = /^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/
const failures = {
  unsupported_audio: '无法解码，请使用有效的 MP3 或 WAV 文件。',
  invalid_duration: '参考音频需要在 1–30 秒之间。',
  invalid_audio: '没有检测到有效的音频信号，请换一个片段。',
  busy: '编码服务正忙，请稍后重新上传。'
}

export function audioForm(file) {
  const extension = file.name.match(/\.(mp3|wav)$/i)?.[1].toLowerCase()
  if (!extension) throw new Error('请选择 MP3 或 WAV 文件。')
  if (!file.size || file.size > 10 * 1024 * 1024) throw new Error('请上传非空且不超过 10 MiB 的音频。')
  const form = new FormData()
  form.append('file', file, 'query.' + extension)
  return form
}

export async function awaitAudio(receipt, read, signal, delay = ms => new Promise(resolve => setTimeout(resolve, ms))) {
  const id = receipt?.query_audio_id
  if (!idPattern.test(id) || receipt.status !== 'queued') throw new Error('上传回执无效。')
  const deadline = Date.now() + 210000
  for (let i = 0; i < 215 && Date.now() < deadline; i++) {
    await delay(i < 5 ? 400 : 1000)
    signal.throwIfAborted()
    const task = await read(id, signal)
    signal.throwIfAborted()
    if (task?.query_audio_id !== id) throw new Error('音频任务不匹配，请重新上传。')
    if (task.status === 'ready') return { kind: 'audio', query_audio_id: id }
    if (task.status === 'failed') throw new Error(failures[task.error_type] || '音频处理失败，请稍后重试。')
    if (!['queued', 'processing'].includes(task.status)) throw new Error('无法读取音频处理状态。')
  }
  throw new Error('等待音频处理超时，请稍后重新上传。')
}
