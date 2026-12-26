import test from 'node:test'
import assert from 'node:assert/strict'
import {parseClaim,deviceUsage} from '../src/views/ai/edge/activation.js'

test('accept a full claim but only forward the code and signed application',()=>{
  const code='PAIR-'+'a'.repeat(32)
  const application={certificate:'certificate',packet:'opaque'}
  assert.deepEqual(parseClaim(JSON.stringify({code,application,offline:false})),{device:code,application})
  for(const fields of [{code:'PAIR-'},{application:null},{application:{packet:'missing'}},{application:{...application,certificate:''}},{application:{...application,extra:1}}])
    assert.throws(()=>parseClaim(JSON.stringify({code,application,...fields})))
})
test('count allocated streams separately from live use and shared model identities',()=>{
  assert.deepEqual(deviceUsage({},()=>1),{allocated:0,used:0,models:0})
  const apps={a:{ID:'a',Streams:2,Models:['x','y']},b:{ID:'b',Streams:1,Models:['x']}}
  assert.deepEqual(deviceUsage(apps,id=>id==='a'?2:0),{allocated:3,used:2,models:2})
})
