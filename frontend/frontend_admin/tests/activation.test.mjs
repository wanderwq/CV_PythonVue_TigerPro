import test from 'node:test'
import assert from 'node:assert/strict'
import {parseClaim,deviceUsage,taskDisplay} from '../src/views/ai/edge/activation.js'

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

test('scheduled and loading tasks can be stopped but do not report live frames',()=>{
  const task={ID:'t',Running:false}
  const row={phase:'scheduled',begin:'19:35',end:'00:03'}
  const status={frames:{t:321},taskStatus:{t:row},lastFrame:100}
  assert.deepEqual(taskDisplay(task,status,true,100),{enabled:true,label:'等待运行时段',plan:'19:35 – 00:03（次日）'})
  row.phase='loading'
  assert.equal(taskDisplay(task,status,true,100).label,'加载模型中')
  row.phase='stopped'
  assert.equal(taskDisplay(task,status,true,100).enabled,false)
  assert.equal(taskDisplay(task,status,false,100).label,'状态未知')
})
test('another active camera cannot keep a stale task live',()=>{
  const task={ID:'t',Running:true}
  const status={frames:{t:5},lastFrame:100,taskStatus:{t:{phase:'running',lastFrame:55}}}
  assert.equal(taskDisplay(task,status,true,100).label,'等待有效帧')
  status.taskStatus.t.lastFrame=99
  assert.equal(taskDisplay(task,status,true,100).label,'推理中 · 5 帧')
  delete status.taskStatus
  assert.equal(taskDisplay(task,status,true,100).label,'推理中 · 5 帧')
})

test('reconnecting or stopping is not healthy even with previously fresh frames',()=>{
  for(const [phase,pattern] of [['reconnecting',/重连/],['stopping',/停止/]]){
    const status={frames:{t:99},taskStatus:{t:{phase,lastFrame:100}}}
    assert.match(taskDisplay({ID:'t',Running:true},status,true,101).label,pattern)
    assert.equal(taskDisplay({ID:'t',Running:true},status,false,101).label,'状态未知')
  }
})
