import test from 'node:test'
import assert from 'node:assert/strict'
import { canPublish } from './publicationAccess.js'

test('another manager can approve a frozen submission, the author cannot', () => {
  const version = { active:true, review:{ state:'pending', mine:false } }
  assert.equal(canPublish(version,true,false,true),true)
  assert.equal(canPublish(version,true,true,true),true)
  assert.equal(canPublish(version,true,true,false),false)
  assert.equal(canPublish(version,false,true,true),false)
  assert.equal(canPublish({...version,digest:'published'},true,true,true),false)
  for (const review of [{state:'pending',mine:true},{state:'pending'},{state:'withdrawn',mine:false},{state:'rejected',mine:false}]) {
    assert.equal(canPublish({...version,review},true,true,true),false)
  }
})
test('only platform can directly publish a new active draft', () => {
  assert.equal(canPublish({active:true},true,true,true),true)
  assert.equal(canPublish({active:true},true,false,true),false)
  assert.equal(canPublish({active:false},true,true,true),false)
})
