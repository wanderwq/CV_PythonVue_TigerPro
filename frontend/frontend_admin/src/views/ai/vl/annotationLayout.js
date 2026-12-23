// Only the outline is shared. Target numbers always refer to the original result.
export function groupBoxes(boxes) {
  const groups = new Map()
  for (const { t, i } of boxes) {
    const key = t.bbox.join(',')
    if (!groups.has(key)) groups.set(key, { key, bbox: t.bbox, indices: [] })
    groups.get(key).indices.push(i)
  }
  return [...groups.values()]
}

const gap = 4
const touches = (a, b, margin = 0) =>
  a.x < b.right + margin && b.x < a.right + margin &&
  a.y < b.bottom + margin && b.y < a.bottom + margin

// Use measured CSS pixels. Try both ends of each edge outside the object.
// A label without a safe position stays in normal flow below the image.
export function placeLabels(groups, sizes, width, height) {
  const rects = groups.map(({ bbox: [x, y, r, b] }) => ({
    x: x * width / 1000, y: y * height / 1000,
    right: r * width / 1000, bottom: b * height / 1000,
  }))
  const used = []
  const positions = {}
  groups.forEach(({ indices }, j) => {
    const box = rects[j]
    for (const i of indices) {
      const size = sizes.get(i)
      if (!size || !size.width || !size.height) continue
      const { width: w, height: h } = size
      const candidates = []
      const left = Math.max(0, Math.min(box.x, width - w))
      const right = Math.max(0, Math.min(box.right - w, width - w))
      for (const y of [box.y - h - gap, box.bottom + gap]) {
        candidates.push([left, y], [right, y])
      }
      for (const y of [box.y, box.bottom - h]) {
        const top = Math.max(0, Math.min(y, height - h))
        candidates.push([box.right + gap, top], [box.x - w - gap, top])
      }
      if (indices.length > 1) {
        candidates.push([left, box.bottom + 2 * gap + h], [left, box.y - 2 * (h + gap)])
      }
      for (const [x, y] of candidates) {
        const tag = { x, y, right: x + w, bottom: y + h }
        if (x < 0 || y < 0 || tag.right > width || tag.bottom > height) continue
        if (used.some(other => touches(tag, other, gap))) continue
        if (rects.some(other => touches(tag, other, 2))) continue
        positions[i] = { position: 'absolute', left: x + 'px', top: y + 'px' }
        used.push(tag)
        break
      }
    }
  })
  return positions
}
