// Store image coordinates only. Zoom, pan and viewport size never enter saved labels.
export const handles = ['nw', 'n', 'ne', 'e', 'se', 's', 'sw', 'w']
export const clamp = (n, min, max) => Math.max(min, Math.min(n, max))

// Coordinates are fractions of image dimensions, ordered as two horizontal
// cross-sections [y, left, right]. Never extrapolate beyond either section.
export function beltMeasurement(box, belt, percent) {
  if (!Array.isArray(belt) || belt.length !== 6 || !belt.every(v => Number.isFinite(v) && v >= 0 && v <= 1)) return null
  const [y0, left0, right0, y1, left1, right1] = belt
  if (y0 >= y1 || left0 >= right0 || left1 >= right1 || box.cy < y0 || box.cy > y1) return null
  const t = (box.cy - y0) / (y1 - y0)
  const left = left0 + t * (left1 - left0)
  const right = right0 + t * (right1 - right0)
  if (box.cx < left || box.cx > right || !(box.w > 0)) return null
  const ratio = box.w * 100 / (right - left)
  const clipped = box.cx - box.w / 2 < left || box.cx + box.w / 2 > right ||
    box.cy - box.h / 2 <= 0.000001 || box.cy + box.h / 2 >= 0.999999
  return { ratio, left, right, clipped, large: ratio + 1e-9 >= percent }
}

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
