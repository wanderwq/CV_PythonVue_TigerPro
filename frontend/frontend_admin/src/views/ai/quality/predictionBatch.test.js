import test from 'node:test'
import assert from 'node:assert/strict'
import {eligible, limit, pinSelection, planFor, runBatch, suggestedSettings, validThreshold} from './predictionBatch.js'

const actor=4
const model={id:6,release:8}
const path='/ai/v5/quality/4/datasets/27'
const sample=n=>({name:'frame-'+n+'.jpg',stem:'train:'+n,status:'open',size:100,boxCount:0})
const snapshot=stem=>({actor,revision:'sha-'+stem,locked:false,task:{generation:0,status:'open'},preview:{total:0,jpeg:'sensitive'}})
function makePlan(n=3){
  const visible=Array.from({length:n},(_,i)=>sample(i))
  const selected=visible.map(r=>pinSelection(r,snapshot(r.stem),actor))
  return {selected,visible,actor,model,threshold:.01,url:path}
}
function response(body){
  const common={author:actor,stem:body.stem,generation:body.generation+1,revision:body.revision}
  if(body.action==='claim')return {...common,status:'claimed'}
  assert.equal(body.action,'predict')
  return {...common,status:'proposed',source:{build:model.id,release:model.release,threshold:body.threshold},boxes:[]}
}
function transport(changes={}){
  return {
    read:async(url,stem)=>snapshot(stem),post:async(url,body)=>response(body),
    stopped:()=>false,progress:()=>{},...changes
  }
}

test('only pristine, visible samples with an explicit, small selection can be proposed',()=>{
  assert.equal(limit,5)
  assert.equal(eligible({...sample(1),boxCount:501}),false)
  assert.equal(eligible({...sample(1),size:12*1024*1024+1}),false)
  for(const status of ['claimed','proposed','negative','accepted','stale','returned']){
    assert.equal(eligible({...sample(0),status}),false)
  }
  for(const n of [0,limit+1])assert.throws(()=>planFor(makePlan(n)))
  const arg=makePlan()
  const plan=planFor(arg)
  assert.equal(JSON.stringify(plan).includes('sensitive'),false)
  assert.ok(Object.isFrozen(plan.rows[0]))
  arg.visible.pop()
  assert.throws(()=>planFor(arg))
  arg.selected=[arg.selected[0],arg.selected[0]]
  assert.throws(()=>planFor(arg))
  for(const changes of [{locked:true},{actor:123},{task:{status:'open',generation:1}},
                         {task:{status:'open',generation:0,boxes:[]}}, {preview:{total:1}}]){
    assert.throws(()=>pinSelection(sample(0),{...snapshot('0'),...changes},actor))
  }
})
test('the model uses the build id, and saved suggestions display their original threshold',()=>{
  assert.deepEqual(suggestedSettings({source:{build:6,release:8,threshold:.01}}),{model:6,threshold:.01})
  assert.deepEqual(suggestedSettings({status:'open'}),{model:undefined,threshold:.5})
  for(const n of [NaN,0,undefined,'0.5',2]){
    assert.equal(validThreshold(n),false)
    assert.throws(()=>planFor({...makePlan(),threshold:n}))
  }
})
test('one request at a time, snapshot pinned, correct revision after claim and no automatic accept',async()=>{
  let active=0
  const calls=[]
  const args=makePlan()
  const plan=planFor(args)
  args.threshold=.9
  args.url='/another'
  const invoke=async(url,action)=>{
    assert.equal(url,path)
    assert.equal(++active,1)
    calls.push(action)
    await Promise.resolve()
    active--
  }
  const {results,halt}=await runBatch(plan,transport({
    read:async(url,stem)=>{await invoke(url,'read');return snapshot(stem)},
    post:async(url,body)=>{
      await invoke(url,body.action)
      assert.equal(body.revision,'sha-'+body.stem)
      if(body.action==='predict'){
        assert.equal(body.generation,1)
        assert.equal(body.model,6)
        assert.equal(body.threshold,.01)
      }else assert.equal(body.generation,0)
      return response(body)
    }
  }))
  assert.equal(halt,'')
  assert.deepEqual(calls,Array(3).fill(['read','claim','predict']).flat())
  assert.ok(results.every(r=>r.status==='done'&&r.note.includes('人工核对')))
})
test('changed image, claimed by another editor, existing proposals and stale versions are skipped',async()=>{
  let writes=0
  const changes=[{revision:'changed'},{task:{status:'claimed',author:2,generation:1}},
    {task:{status:'proposed',boxes:[],generation:1}},{locked:true}]
  const {results}=await runBatch(planFor(makePlan(4)),transport({
    read:async(url,stem)=>({...snapshot(stem),...changes.shift()}),post:async()=>{writes++}
  }))
  assert.equal(writes,0)
  assert.ok(results.every(r=>r.status==='skipped'))
})
test('stop or context switch at each await boundary never dispatches another write',async()=>{
  for(const phase of ['before','read','claim','predict']){
    const calls=[]
    let stop=phase==='before'
    const {results}=await runBatch(planFor(makePlan()),transport({
      stopped:()=>stop,
      read:async(url,stem)=>{calls.push('read');stop=phase==='read';return snapshot(stem)},
      post:async(url,body)=>{calls.push(body.action);stop=phase===body.action;return response(body)}
    }))
    assert.deepEqual(calls,['read','claim','predict'].slice(0,['before','read','claim','predict'].indexOf(phase)))
    assert.equal(results[0].status,phase==='predict'?'done':phase==='claim'?'claimed':'stopped')
    assert.equal(results[1].status,'stopped')
    assert.equal(results[2].status,'stopped')
  }
})
test('conflict and deterministic failures remain separate from successful predictions',async()=>{
  const {results}=await runBatch(planFor(makePlan()),transport({
    post:async(url,body)=>{
      if(body.stem==='train:0')throw {response:{status:409}}
      if(body.stem==='train:1'&&body.action==='predict')throw {response:{status:400,data:{message:'辅助标注超时'}}}
      return response(body)
    }
  }))
  assert.deepEqual(results.map(r=>r.status),['skipped','failed','done'])
  assert.match(results[1].note,/已领取.*超时/)
})
test('ambiguous writes, permission loss and unexpected replies halt the queue without automatic retry',async()=>{
  for(const reason of ['timeout','denied','wrongUser','wrongSource']){
    let calls=0
    const {results,halt}=await runBatch(planFor(makePlan()),transport({
      post:async(url,body)=>{
        calls++
        if(reason==='timeout')throw new Error('timeout')
        if(reason==='denied')throw {response:{status:403}}
        if(reason==='wrongUser')return {...response(body),author:99}
        if(body.action==='predict')return {...response(body),source:{build:123}}
        return response(body)
      }
    }))
    assert.ok(halt)
    assert.equal(calls,reason==='wrongSource'?2:1)
    assert.equal(results[0].status,reason==='denied'?'failed':'unknown')
    assert.ok(results.slice(1).every(r=>r.status==='stopped'))
  }
})
