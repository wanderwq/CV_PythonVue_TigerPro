import test from 'node:test'
import assert from 'node:assert/strict'
import {matchRelease, readDraft, writeDraft, restoreTargets} from '../src/views/ai/edge/delivery.js'
const app={ID:'p5-4',Version:1,Contract:{},Chip:'BM1684X'}
test('never substitute a different app or version',()=>{
  const apps=[{...app,Version:2},app]
  assert.equal(matchRelease(apps, 'p5-4','1'),app)
  assert.equal(matchRelease(apps, 'p5-4','3'),undefined)
  assert.equal(matchRelease([{...app,Contract:null}], 'p5-4','1'),undefined)
})
test('customer, operator and project scope a delivery draft; restore valid targets only',()=>{
  const cache=new Map()
  globalThis.sessionStorage={getItem:k=>cache.get(k),setItem:(k,v)=>cache.set(k,v),removeItem:k=>cache.delete(k)}
  const user={userInfo:{id:9}}
  const d={app:'p5-4',version:1,targets:['a','b','c','d'],allocation:{a:3,b:2,c:1,d:4}}
  writeDraft(user,11,1,d)
  assert.deepEqual(readDraft(user,11,1),d)
  for(const args of [[user,11,2],[user,12,1],[{userInfo:{id:10}},11,1]])assert.equal(readDraft(...args),null)
  const b={ID:'a',Apps:{},Chip:app.Chip,Capacity:8}
  const boxes=[b,{...b,ID:'b',Chip:'other'},{...b,ID:'d',Apps:{'p5-4':{Version:1,Streams:5}}}]
  assert.deepEqual(restoreTargets(boxes,app,d),{targets:['a'],allocation:{a:3},invalid:['b','c','d']})
  writeDraft(user,11,1,null)
  assert.equal(readDraft(user,11,1),null)
})
