import test from 'node:test'
import assert from 'node:assert/strict'
import { advancedReason, deliveredAppQuery, draftKey, presetFields, requestedItem, quotaHint, detectionSample, previewFailure } from './authoring.js'

test('explicit IDs cannot fall back to the first project, build, or release',()=>{
  const list=[{id:4},{id:9}]
  assert.equal(requestedItem(list,'9'),list[1])
  for (const id of [5,'unknown','4.0',['4'],undefined]) assert.equal(requestedItem(list,id),null)
})
test('received app opens its own grant and exact published version only',()=>{
  const row={id:28,target:19,customer:6,active:true,version:4,rights:['deploy']}
  const item={ID:'p5-29',Version:4,Policy:{Grant:28,Project:19,Customer:6},Contract:{Runtime:'se7-yolo11-v1'}}
  assert.deepEqual(deliveredAppQuery(row,[{...item,ID:'other',Version:2},item]),{app:'p5-29',version:4,project:19,customer:6})
  for(const x of [{active:false},{rights:[]},{target:2},{customer:7},{version:3},{id:111}])
    assert.equal(deliveredAppQuery({...row,...x},[item]),null)
  assert.equal(deliveredAppQuery(row,[{...item,Contract:null}]),null)
  assert.equal(deliveredAppQuery(row,[item,item]),null)
})
test('allowance uses metered GPU usage and pending reservations, never a negative balance',()=>{
  const s={Limits:{Hours:7},Hours:3.5,Reserved:{Hours:1}}
  assert.match(quotaHint(s),/2.5 卡时/)
  assert.match(quotaHint({...s,Hours:7.1}),/核对/)
  assert.match(quotaHint({...s,Limits:{Hours:-1}}),/不限/)
  assert.match(quotaHint(null),/核对/)
})
test('preset changes are isolated to the draft, no edits to the source field contract',()=>{
  const fields={Confidence:{Default:81},Region:{Options:['left']}}
  const crowd=presetFields(fields,'crowd'),line=presetFields(fields,'line')
  assert.equal(crowd.Advanced.MinObjects.Default,3)
  assert.equal(crowd.Advanced.Mode.Default,3)
  assert.equal(line.Advanced.LineY.Default,50)
  assert.equal(presetFields(fields,'count').Advanced.Mode.Default,4)
  crowd.Region.Options.push('polygon')
  assert.deepEqual(fields,{Confidence:{Default:81},Region:{Options:['left']}})
  const user={userInfo:{id:4},contextOrgId:6}
  const keys=[draftKey(user,1,5),draftKey(user,1,6),draftKey(user,2,5),draftKey({...user,contextOrgId:7},1,5),draftKey({...user,userInfo:{id:6}},1,5)]
  assert.equal(new Set(keys).size,keys.length)
})
test('advanced graph never gets flattened into a linear template',()=>{
  const graph={nodes:['source.rtsp','detect.yolo','logic.alert','sink.overlay','sink.db'].map((type,id)=>({type,id,extra:'keep'})),
    edges:[[0,1],[1,2],{source:2,target:3,bend:{x:6}},[2,4]]}
  const before=JSON.stringify(graph)
  assert.equal(advancedReason(graph),'')
  assert.equal(JSON.stringify(graph),before)
  assert.match(advancedReason({...graph,nodes:graph.nodes.concat({type:'logic.classes',id:'filter'})}),/filter/)
  assert.match(advancedReason({...graph,edges:graph.edges.concat([[1,3]])}),/连线/)
  assert.match(advancedReason({...graph,edges:graph.edges.slice(1)}),/删除/)
})
test('cloud sample check binds exact project, model and threshold, no persisted events',()=>{
  const dag=detectionSample(21,45,38)
  assert.equal(dag.projectId,21)
  assert.deepEqual(dag.nodes[1].config,{releaseId:45,conf:.38,sampleFps:5})
  assert.deepEqual(dag.nodes.map(n=>n.type),['source.rtsp','detect.yolo','sink.overlay'])
})

test('image preview distinguishes client and upstream timeouts from permission failures',()=>{
  for(const error of [{code:'ECONNABORTED'},{code:'ETIMEDOUT'},{response:{status:504}}])
    assert.match(previewFailure(error),/等待超时/)
  assert.equal(previewFailure({response:{status:403,data:{message:'模型授权失效'}}}),'模型授权失效')
})
