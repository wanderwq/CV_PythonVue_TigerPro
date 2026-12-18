import request from '../../../api/request'

const base = '/ai/vl'
export const api = {
  catalog: () => request.get(base + '/catalog'),
  versions: (code) => request.get(base + '/algorithms/' + code),
  edit: (code, data) => request.put(base + '/algorithms/' + code, data),
  settings: (data) => request.put(base + '/settings', data),
  preview: (data) => request.post(base + '/preview', data),
  analyze(file, task) {
    const data = new FormData()
    data.append('file', file, 'image.jpg')
    data.append('task', JSON.stringify(task))
    data.append('confirm', 'yes')
    return request.post(base + '/analyze', data, { timeout: 140000 })
  },
  records: (params) => request.get(base + '/records', { params }),
  record: (id) => request.get(base + '/records/' + id),
  review: (id, data) => request.put(base + '/records/' + id, data),
}
export const clone = (value) => JSON.parse(JSON.stringify(value))
