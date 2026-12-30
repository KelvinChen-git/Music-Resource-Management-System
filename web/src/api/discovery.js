import request from '@/utils/request'

export function searchDiscovery(data, signal) {
  return request({ url: '/discovery/search', method: 'post', data, signal })
}

export async function submitQueryAudio(data, signal) {
  const response = await request({ url: '/discovery/query-audio', method: 'post', data, signal, timeout: 45000 })
  return response.data
}

export async function queryAudioStatus(id, signal) {
  const response = await request({ url: '/discovery/query-audio/' + encodeURIComponent(id), signal })
  return response.data
}
