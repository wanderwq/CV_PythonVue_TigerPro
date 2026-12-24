import test from 'node:test'
import assert from 'node:assert/strict'
import { beltMeasurement } from '../src/views/ai/training/boxEditing.js'

test('measure across the belt at the center row, including threshold equality', () => {
  const belt = [0, .3, .7, 1, .1, .9]
  const box = { cx: .5, cy: .5, h: .1, w: .18 }
  const actual = beltMeasurement(box, belt, 30)
  assert.ok(Math.abs(actual.ratio - 30) < 1e-9)
  assert.ok(actual.large && !actual.clipped)
  assert.equal(beltMeasurement(box, belt, 31).large, false)
  assert.equal(beltMeasurement({ ...box, cy: .2 }, belt, 31).large, true)
  assert.equal(beltMeasurement({ ...box, cy: .96 }, belt, 20).clipped, true)
  assert.equal(beltMeasurement({ ...box, cx: .21 }, belt, 20).clipped, true)
  assert.equal(beltMeasurement({ ...box, cx: .15 }, belt, 20), null)
  for (const bad of [null, [], [0,.6,.4,1,.1,.9], [.6,.1,.9,.8,.1,.9], [0,.1,NaN,1,.1,.9]]) {
    assert.equal(beltMeasurement(box, bad, 30), null)
  }
})
