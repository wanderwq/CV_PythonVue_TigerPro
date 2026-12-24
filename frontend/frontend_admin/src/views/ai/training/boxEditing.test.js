import test from 'node:test'
import assert from 'node:assert/strict'
import { handles, transformBox, fromCorners, imageRect, nextPending } from './boxEditing.js'

const original = { classId: 1, cx: 0.5, cy: 0.5, w: 0.5, h: 0.5 }
const image = { width: 640, height: 320 }
test('each resize handle moves only its own edges and keeps class', () => {
  for (const side of handles) {
    const b = transformBox(original, side, 0.125, -0.125, image)
    assert.equal(b.classId, 1)
    assert.equal(b.cx - b.w/2, side.includes('w') ? 0.375 : 0.25)
    assert.equal(b.cx + b.w/2, side.includes('e') ? 0.875 : 0.75)
    assert.equal(b.cy - b.h/2, side.includes('n') ? 0.125 : 0.25)
    assert.equal(b.cy + b.h/2, side.includes('s') ? 0.625 : 0.75)
    for (const delta of [-2, 2]) {
      const {cx, cy, w, h} = transformBox(original, side, delta, delta, image)
      assert.ok(w > 0 && h > 0 && cx-w/2 >= 0 && cx+w/2 <= 1 && cy-h/2 >= 0 && cy+h/2 <= 1)
    }
  }
})
test('moves clamp at the image edges and reverse drag draws the same box', () => {
  assert.deepEqual(transformBox(original,'move',-3,4,image), {...original,cx:0.25,cy:0.75})
  assert.deepEqual(fromCorners(0.75,0.75,0.25,0.25), fromCorners(0.25,0.25,0.75,0.75))
})
test('fit centers the image and panning cannot lose it', () => {
  const view = {width:400,height:400}
  assert.deepEqual(imageRect(view,image,1,{x:0,y:0}),{width:400,height:200,x:0,y:100})
  assert.deepEqual(imageRect(view,image,3,{x:-900,y:900}),{width:1200,height:600,x:-800,y:0})
})
test('next unresolved follows group order, skips resolved, wraps and never jumps to self', () => {
  const a={review:{priority:true}}, b={review:{resolved:true}}, c={review:{}}
  assert.equal(nextPending([a,{},b,c],a),c)
  assert.equal(nextPending([a,b,c],c),a)
  assert.equal(nextPending([a,b],a),null)
  assert.equal(nextPending([],null),null)
})
