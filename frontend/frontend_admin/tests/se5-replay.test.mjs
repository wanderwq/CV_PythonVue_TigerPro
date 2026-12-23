import test from 'node:test'
import assert from 'node:assert/strict'
import { gradeReplay } from '../src/views/ai/video/replay.mjs'

const row = (sec, label = '举手') => ({ sec, label })
const truth = (start, end) => ({ start, end, label: '举手' })
const replay = { targets: ['举手'], events: [row(4), row(2), row(3), row(1, '其他')] }
test('inclusive times, one event per range, no cross-class or duplicate credit', () => {
  const r = gradeReplay(replay, [truth(1, 4), truth(2, 2), truth(6, 7)], 8)
  assert.deepEqual([r.hits, r.extra, r.missing], [2, 2, 1])
  assert.deepEqual(r.missed, [truth(6, 7)])
  assert.equal(r.precision, .5)
  assert.equal(r.recall, 2/3)
  assert.equal(replay.events[0].sec, 4)
})
test('empty controls are not perfect detection', () => {
  const r = gradeReplay({ ...replay, events: [] }, [], 8)
  assert.equal(r.precision, null)
  assert.equal(r.recall, null)
  assert.equal(gradeReplay(replay, [], 8).extra, 4)
})
test('reject invalid reference or truncated predictions', () => {
  for (const t of [truth(-1, 1), truth(2, 1), truth(0, 9), truth(null, 2), truth(0, NaN)]) {
    assert.throws(() => gradeReplay(replay, [t], 8))
  }
  assert.throws(() => gradeReplay({ ...replay, truncated: true }, [], 8))
})
