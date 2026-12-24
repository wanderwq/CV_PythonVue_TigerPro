// Store image coordinates only. Zoom, pan and viewport size never enter saved labels.
export const handles = ['nw', 'n', 'ne', 'e', 'se', 's', 'sw', 'w']
export const clamp = (n, min, max) => Math.max(min, Math.min(n, max))

export function fromCorners(x1, y1, x2, y2) {
  return { cx: (x1 + x2) / 2, cy: (y1 + y2) / 2, w: Math.abs(x2 - x1), h: Math.abs(y2 - y1) }
}

export function transformBox(box, mode, dx, dy, image) {
  const { cx, cy, w, h } = box
  if (mode === 'move') {
    return { ...box, cx: clamp(cx + dx, w / 2, 1 - w / 2), cy: clamp(cy + dy, h / 2, 1 - h / 2) }
  }
  let left = cx - w / 2, top = cy - h / 2, right = cx + w / 2, bottom = cy + h / 2
  const minW = Math.min(w, 1 / image.width)
  const minH = Math.min(h, 1 / image.height)
  if (mode.includes('w')) left = clamp(left + dx, 0, right - minW)
  if (mode.includes('e')) right = clamp(right + dx, left + minW, 1)
  if (mode.includes('n')) top = clamp(top + dy, 0, bottom - minH)
  if (mode.includes('s')) bottom = clamp(bottom + dy, top + minH, 1)
  return { ...box, ...fromCorners(left, top, right, bottom) }
}

export function imageRect(view, image, zoom, pan) {
  const scale = Math.min(view.width / image.width, view.height / image.height) * zoom
  const width = image.width * scale, height = image.height * scale
  const axis = (space, size, shift) => size <= space
    ? (space - size) / 2
    : clamp((space - size) / 2 + shift, space - size, 0)
  return { x: axis(view.width, width, pan.x), y: axis(view.height, height, pan.y), width, height }
}

export function nextPending(group, current) {
  const index = group.indexOf(current)
  for (let i = 1; i <= group.length; i++) {
    const sample = group[(index + i) % group.length]
    if (sample !== current && sample.review && !sample.review.resolved) return sample
  }
  return null
}
