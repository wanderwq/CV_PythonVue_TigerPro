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

import {matchingOrders,remainingDraft,continueBinding,retryDraft,resourceWarnings,reservationText,orderHelp} from '../src/views/ai/edge/delivery.js'

test('activation resumes only the original signed-in operator and the confirmed device',()=>{
  const binding='a'.repeat(32)
  const draft={...saved,binding,offline:true,due:0}
  const device={...soleBox,ID:'new'}
  const ack={id:binding,device:'new',state:'done',op:'bind',author:9}
  for(const delta of [{state:'offline'},{state:'sent'},{state:'failed'},{op:'deploy'},{author:8},{device:'elsewhere'},{id:'unrelated'}])
    assert.equal(continueBinding(draft,[{...ack,...delta}],[device],9),null)
  assert.equal(continueBinding(draft,[ack],[],9),null)
  assert.deepEqual(continueBinding(draft,[ack],[device],9),{
    device:'new',draft:{...saved,offline:true,due:0,targets:['box','new'],allocation:{box:3,new:1}}
  })
  assert.equal(continueBinding(saved,[ack],[device],9),null)
})
test('a saved order ID, operator and selected devices must all match before resuming',()=>{
  const original={id:'order',appId:saved.app,version:1,device:'box',author:9,op:'deploy',state:'queued'}
  const unrelated=[{author:91},{version:2},{device:'another'},{appId:'different'},{op:'uninstall'}].map(e=>({...original,...e}))
  assert.deepEqual(matchingOrders(saved,[...unrelated,original],9),[original])
  const submitted={...saved,requests:['order']}
  assert.deepEqual(matchingOrders(submitted,[...unrelated,{...original,id:'different'}],9),[])
  const done={...original,state:'done'}
  assert.deepEqual(matchingOrders(saved,[done],9),[])
  assert.deepEqual(matchingOrders(submitted,[done],9),[done])
})
test('partial batch preserves unquoted and rejected devices with the original times and allocations',()=>{
  const draft={...saved,targets:['one','two','three'],allocation:{one:1,two:2,three:3},requests:['id'],due:123,offline:false}
  assert.deepEqual(remainingDraft(draft,['one']),{
    ...draft,targets:['two','three'],allocation:{two:2,three:3},requests:[]
  })
  assert.equal(remainingDraft(draft,draft.targets),null)
  const row={appId:saved.app,version:1,device:'box',streams:3,state:'failed',offline:true,due:0}
  assert.deepEqual(retryDraft([row]),{...saved,offline:true,due:0})
  const late={...row,offline:false,due:120}
  assert.deepEqual(retryDraft([late]),{...saved,offline:false,due:120})
  assert.equal(scheduleBlocked(retryDraft([late]).due,false,150),true)
  assert.equal(retryDraft([row,late]),null)
})
test('review flags resource pressure separately from a change in authorization',()=>{
  const r={fresh:true,componentBytes:2097152,availableMiB:1,memoryMiB:0,activeStreams:2,warmingStreams:1,maxStreams:3,cycleMs:180,budgetMs:160}
  assert.equal(resourceWarnings(r).length,4)
  assert.equal(resourceWarnings({...r,equivalentMs:70}).length,3)
  assert.match(resourceWarnings({fresh:true,detectorMs:161,budgetMs:1800,equivalentMs:850})[0],/检测频率/)
  assert.match(resourceWarnings({fresh:false})[0],/缺少/)
  const old={Delta:{Streams:1,Models:0},Held:{Streams:1,Models:1},Limits:{Streams:2,Models:-1},Rows:[{Device:'d',Resources:r}]}
  const next=(overrides)=>({...old,Rows:[{Device:'d',Resources:{...r,...overrides}}]})
  assert.deepEqual(quoteChanges(old,next({sampledAt:123,cycleMs:185})),[])
  assert.match(quoteChanges(old,next({cycleMs:110}))[0],/资源/)
})
test('orders show current reservation rather than total streams or an unknown zero',()=>{
  const j={op:'deploy',state:'offline',streams:7}
  assert.match(reservationText(j),/待核对/)
  assert.match(reservationText({...j,reservation:{devices:0,streams:2,models:['M']}}),/2 路.*M/)
  assert.match(orderHelp(j),/回执/)
  assert.match(orderHelp({...j,verify:true}),/勿重复/)
  assert.match(reservationText({op:'bind',reservation:{devices:1}}),/1 台/)
  assert.match(reservationText({op:'unbind',reservation:{devices:0}}),/仍占用/)
})
