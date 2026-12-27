import test from 'node:test'
import assert from 'node:assert/strict'
import {matchRelease, readDraft, writeDraft, restoreTargets, resumeDelivery, scheduleBlocked} from '../src/views/ai/edge/delivery.js'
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

import {releaseEstimate,quoteChanges,versionChanges,describeRelease,impactLabel} from '../src/views/ai/edge/delivery.js'
test('installed references remain shared until the last app is removed',()=>{
  const apps=[{Models:['same','A']},{Models:['same','B','unknown']}]
  const refs={same:2,A:2,B:1}
  assert.deepEqual(releaseEstimate(apps,refs),{released:['same','B'],shared:['A'],unknown:['unknown']})
  assert.deepEqual(releaseEstimate(apps.slice(0,1),refs).shared,['same','A'])
})
test('repeat a review only for changed terms and site configuration',()=>{
  const old={Delta:{Streams:1,Models:0},Held:{Streams:1,Models:1},Limits:{Streams:2,Models:-1},Rows:[{Device:'d',Seq:1}]}
  assert.deepEqual(quoteChanges(old,{...old,Revision:2}),[])
  assert.equal(quoteChanges(old,{...old,Held:{...old.Held,Streams:2},Rows:[{Device:'d',Seq:2}]}).length,2)
  assert.match(impactLabel({group:'tasks',name:'巡查',begin:'23:00',end:'03:00'}),/次日/)
})
test('compare exact versions and describe selected rule',()=>{
  const a={...app,Models:['1'],Contract:{Confidence:{Default:82},Advanced:{Mode:{Default:2}}}}
  assert.match(describeRelease(a),/越线/)
  assert.match(versionChanges(a,{...a,Contract:{Confidence:{Default:52}}})[0],/52 → 82/)
})
test('draft survives tab close, stays scoped, and clears migrated session state',()=>{
  const cache=new Map()
  globalThis.localStorage={getItem:k=>cache.get(k),setItem:(k,v)=>cache.set(k,v),removeItem:k=>cache.delete(k)}
  const user={userInfo:{id:9}},d={app:app.ID,version:1,targets:[],allocation:{},requests:['order-id']}
  writeDraft(user,11,1,d)
  globalThis.sessionStorage={getItem:()=>null,removeItem:()=>{}}
  assert.deepEqual(readDraft(user,11,1),d)
  assert.equal(readDraft(user,12,1),null)
  writeDraft(user,11,1,null)
  assert.equal(readDraft(user,11,1),null)
  delete globalThis.localStorage
})

const soleBox={ID:'box',Apps:{},Chip:app.Chip,Capacity:8}
const saved={app:app.ID,version:1,targets:['box'],allocation:{box:3}}
test('resume only the matching delivery including its method, time and explicit empty selection',()=>{
  const offline={...saved,offline:true,due:0}
  assert.deepEqual(resumeDelivery([soleBox],app,offline),{
    targets:['box'],allocation:{box:3},invalid:[],offline:true,due:0
  })
  assert.deepEqual(resumeDelivery([soleBox],app,{...saved,offline:false,due:240}),{
    targets:['box'],allocation:{box:3},invalid:[],offline:false,due:240
  })
  const cleared={...offline,targets:[],allocation:{}}
  assert.deepEqual(resumeDelivery([soleBox],app,cleared).targets,[])
  for(const other of [{...app,Version:2},{...app,ID:'other'}]){
    assert.deepEqual(resumeDelivery([soleBox],other,cleared),{
      targets:['box'],allocation:{},invalid:[],offline:false,due:0
    })
  }
  assert.deepEqual(resumeDelivery([soleBox],app,saved),{
    targets:['box'],allocation:{box:3},invalid:[],offline:false,due:0
  })
  assert.deepEqual(resumeDelivery([soleBox],app,null,{box:{pending:'job'}}).targets,[])
})
test('expired schedules remain visible and blocked until changed or explicitly cancelled',()=>{
  const due=resumeDelivery([soleBox],app,{...saved,due:120}).due
  assert.equal(due,120)
  assert.equal(scheduleBlocked(due,false,119),false)
  assert.equal(scheduleBlocked(due,false,120),true)
  assert.equal(scheduleBlocked(due,false,121),true)
  assert.equal(scheduleBlocked(due,true,121),true)
  assert.equal(scheduleBlocked(150,false,121),false)
  assert.equal(scheduleBlocked(0,false,121),false)
  assert.equal(scheduleBlocked(0,true,121),false)
})
test('only persist deployment fields, never claims or codes, and reject a damaged appointment',()=>{
  const user={userInfo:{id:74}}
  const cache=new Map()
  globalThis.sessionStorage={getItem:k=>cache.get(k),setItem:(k,v)=>cache.set(k,v),removeItem:k=>cache.delete(k)}
  for(const opts of [{offline:true,due:0},{offline:false,due:1800000000}]){
    const draft={...saved,...opts,requests:['order-id']}
    assert.ok(writeDraft(user,5,4,{...draft,Code:'C4-example',application:'claim-file',secret:'private',
      targets:['box','PAIR-example'],allocation:{box:3,'PAIR-example':2},requests:['order-id','E4-example']}))
    assert.deepEqual(readDraft(user,5,4),draft)
    assert.deepEqual(JSON.parse([...cache.values()][0]),draft)
  }
  writeDraft(user,5,4,{...saved,due:'invalid'})
  const restored=resumeDelivery([soleBox],app,readDraft(user,5,4))
  assert.ok(scheduleBlocked(restored.due,restored.offline,123))
  writeDraft(user,5,4,null)
})
