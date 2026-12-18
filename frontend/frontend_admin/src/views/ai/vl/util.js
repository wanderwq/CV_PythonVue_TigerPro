export function boxStyle([x, y, r, b]) {
  return { left: x / 10 + '%', top: y / 10 + '%', width: (r - x) / 10 + '%', height: (b - y) / 10 + '%' }
}
export function downloadJSON(data) {
  const url = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' }))
  const link = document.createElement('a')
  link.href = url
  link.download = 'vl-' + data.id + '.json'
  link.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}
