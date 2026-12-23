import { test } from 'node:test'
import assert from 'node:assert/strict'
import { groupBoxes, placeLabels } from '../src/views/ai/vl/annotationLayout.js'

function run(boxes, width, height, tagWidth = 105) {
  const groups = groupBoxes(boxes)
  const sizes = new Map(boxes.map(({ i }) => [i, { width: tagWidth, height: 24 }]))
  const positions = placeLabels(groups, sizes, width, height)
  const placed = []
  for (const style of Object.values(positions)) {
    const x = parseFloat(style.left)
    const y = parseFloat(style.top)
    assert(x >= 0 && x + tagWidth <= width)
    assert(y >= 0 && y + 24 <= height)
    for (const { bbox: [l, t, r, b] } of groups) {
      assert(x + tagWidth <= l * width / 1000 || x >= r * width / 1000 ||
        y + 24 <= t * height / 1000 || y >= b * height / 1000)
    }
    for (const [a, b] of placed) {
      assert(Math.abs(a - x) >= tagWidth + 4 || Math.abs(b - y) >= 28)
    }
    placed.push([x, y])
  }
  return { positions, groups }
}

const target = (i, bbox) => ({ i, t: { bbox } })

test('shared bounds retain original target indices and separate labels', () => {
  const boxes = [target(0, [200,65,912,270]), target(3, [200,65,912,270])]
  const before = structuredClone(boxes)
  for (const w of [345, 260, 160]) {
    const { groups, positions } = run(boxes, w, w * 1.36)
    assert.deepEqual(groups.map(g => g.indices), [[0,3]])
    assert.deepEqual(Object.keys(positions), ['0','3'])
  }
  assert.deepEqual(boxes, before)
})

test('touching and nested targets keep independent outlines without clipping', () => {
  const boxes = [
    target(0, [0,0,580,900]), target(1, [90,60,550,600]),
    target(2, [520,0,990,910]), target(3, [980,980,1000,1000]),
  ]
  const { groups, positions } = run(boxes, 660, 470)
  assert.equal(groups.length, 4)
  assert(Object.keys(positions).length >= 2)
})

test('adjacent fire and smoke on a narrow display use free space along the sides', () => {
  const boxes = [target(0, [557,22,935,897]), target(1, [118,0,547,500])]
  for (const w of [244, 344, 660]) {
    const { positions } = run(boxes, w, w * 0.71, 50)
    assert.equal(Object.keys(positions).length, 2)
  }
  assert.deepEqual(run([target(0, [0,0,1000,1000])], 340, 280).positions, {})
})

test('a small display with many labels falls back to the list below the image', () => {
  const boxes = Array.from({ length: 200 }, (_, i) => target(i, [20,200,980,800]))
  const { groups, positions } = run(boxes, 160, 180, 130)
  assert.equal(groups[0].indices.length, 200)
  assert(Object.keys(positions).length < 200)
  assert.deepEqual(run(boxes, 0, 0).positions, {})
  assert.deepEqual(run([], 320, 200).positions, {})
})
