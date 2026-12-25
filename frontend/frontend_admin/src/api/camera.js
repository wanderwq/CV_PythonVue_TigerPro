import { mediaContext } from '../utils/organizationContext'
import request from './request'
import { useUserStore } from '../store/user'

/** MJPEG 长连接开发态直连后端，避免经 Vite 代理断流时刷 ECONNRESET */
function streamOrigin() {
  const fromEnv = (import.meta.env.VITE_API_ORIGIN || '').replace(/\/$/, '')
  if (fromEnv) return fromEnv
  if (import.meta.env.DEV) return 'http://127.0.0.1:5001'
  return ''
}

export const cameraApi = {
  wall: () => request.get('/camera/wall'),
  savePlan: (data) => request.post('/camera/wall/plans', data),
  removePlan: (id, revision) => request.delete('/camera/wall/plans/' + id, { data: { revision } }),
  group: (ids, path) => request.put('/camera/wall/groups', { ids, path }),
  probe: (id, signal) => request.post('/camera/wall/probe/' + id, {}, { signal, timeout: 12000 }),
  list: (params) => request.get('/camera', { params }),
  get: (id) => request.get(`/camera/${id}`),
  add: (data) => request.post('/camera', data),
  update: (data) => request.put(`/camera/${data.id}`, data),
  remove: (id) => request.delete(`/camera/${id}`),
  batchRemove: (ids) => request.post('/camera/batch-delete', { ids }),
  devices: () => request.get('/camera/devices'),
  upload: (formData) =>
    request.post('/camera/upload', formData, { headers: { 'Content-Type': 'multipart/form-data' } }),
  screenPushStatus: () => request.get('/camera/screen-push'),
  screenPushCommand: (params) => request.get('/camera/screen-push/command', { params }),
  screenPushStart: (data) => request.post('/camera/screen-push/start', data),
  screenPushStop: () => request.post('/camera/screen-push/stop'),
  // MJPEG 预览：<img> 不能带 header，token 走 query
  // forCapture=true 时走同源 /api 代理，供 canvas 抓帧（避免 127.0.0.1 跨域污染画布）
  streamUrl: (id, bust = '', check = false, forCapture = false) => {
    const token = useUserStore().token
    const q = bust ? `&_=${encodeURIComponent(bust)}` : ''
    const chk = check ? '&check=1' : ''
    const origin = forCapture ? '' : streamOrigin()
    return `${origin}/api/camera/${id}/stream?jwt=${encodeURIComponent(token)}${mediaContext(useUserStore().contextOrgId)}${q}${chk}`
  },
}
