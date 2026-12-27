import {test} from 'node:test'
import assert from 'node:assert/strict'
import {normalizedDetections,checkSequence} from './alertRules.js'
import {modelDestination,recommendations} from '../training/baseModels.js'
const fields=(rules={},region='full')=>({Confidence:{Default:60},Region:{Default:region},Interval:{Default:2},
  Advanced:Object.fromEntries(Object.entries(rules).map(([key,Default])=>[key,{Default}]))})
const detection=(x=.3,y=.3,id=0)=>({score:.92,id,box:[x-.1,y-.1,x+.1,y+.1]})
const frames=(...rows)=>rows.map((boxes,i)=>({name:i,boxes}))
test('normalizes real image coordinates and selects exact detector classes',()=>{
  const [item]=normalizedDetections({width:200,height:100,boxes:[{classId:0,confidence:.95,bbox:[10,20,150,87]}]})
  assert.deepEqual(item,{id:0,score:.95,box:[.05,.2,.75,.87]})
  assert.throws(()=>normalizedDetections({boxes:[]}))
})
test('crossing needs class, IoU, surviving track and a center on the opposite side of the line',()=>{
  const above=[detection(.3,.46)],below=[detection(.3,.54)]
  const event=(a,b,age=2)=>checkSequence(frames(a,[],b),fields({Mode:2,TrackAge:age}),5)[2].triggered
  assert.ok(event(above,below))
  assert.ok(event(below,above))
  assert.ok(!event(above,below,1))
  assert.ok(!event(above,[detection(.3,.54,1)]))
  assert.ok(!event(above,[detection(.9,.54)]))
  assert.ok(!event(above,above))
})
test('crowd, count, area, region, confidence and combined timing gates',()=>{
  const pair=[detection(),detection(.3,.7)],group=pair.concat(detection(.8,.2))
  const timeline=checkSequence(frames(pair,group,group,group,group,[],group),fields({Mode:3,MinObjects:3,MinFrames:2,Duration:1}),1)
  assert.deepEqual(timeline.map(r=>r.triggered),[false,false,true,false,true,false,false])
  assert.equal(timeline[3].reason,'告警间隔内')
  assert.equal(checkSequence(frames(group),fields({Mode:4},'left'),5)[0].selected,2)
  assert.equal(checkSequence(frames(group),fields({MinArea:5}),1)[0].selected,0)
  assert.equal(checkSequence(frames([{...pair[0],score:.59}]),fields(),5)[0].selected,0)
  assert.equal(checkSequence(frames(pair,pair),fields({MinFrames:2}),.2)[1].count,1)
})
test('catalog ranks grants and name matches and only routes with a resolved release',()=>{
  const options=recommendations([{name:'头盔',id:1},{name:'入口人员',id:2},{name:'车辆',id:3}],[{publicId:3}],['人员'])
  assert.deepEqual(options.map(m=>m.id),[3,2,1])
  assert.equal(modelDestination(1,{action:'grant'}),null)
  assert.deepEqual(modelDestination(3,{action:'wizard',release:8}),{name:'publications',query:{project:3,model:8}})
  assert.equal(modelDestination(3,{action:'build',release:9}).name,'aiBuilds')
})

import {validPolygon,detectors,checkGraphSequence} from './alertRules.js'
import {chipProgress} from '../training/baseModels.js'
import {canKeepCanvas} from './authoring.js'
test('per-node ROI, cascades, independent alert branches, labels and event sink',()=>{
  const graph={projectId:7,nodes:[
    {id:'input',type:'source.rtsp',config:{cameraId:1}},
    {id:'person',type:'detect.yolo',config:{releaseId:8}},
    {id:'badge',type:'detect.yolo',config:{releaseId:9}},
    {id:'badge2',type:'detect.yolo',config:{releaseId:9,nms:.45}},
    {id:'colors',type:'logic.classes',config:{classes:['red']}},
    {id:'alarm',type:'logic.alert',config:{region:[[0,0],[0,.5],[.5,.5],[.5,0]]}},
    {id:'event',type:'sink.db'},
    {id:'overlay',type:'sink.overlay'}
  ],edges:[['input','person'],['person','badge'],['input','badge2'],['badge','colors'],['colors','alarm'],
    ['alarm','event'],['badge2','overlay']]}
  assert.equal(detectors(graph).length,2)
  assert.deepEqual(detectors(graph)[1].nodes,['badge','badge2'])
  const item=(x,label)=>({...detection(x,.3),label})
  const badge=[item(.8,'red'),item(.3,'red'),item(.3,'blue')]
  const frames=[{name:'1',predictions:{person:[detection()],badge,badge2:badge}}]
  const [result]=checkGraphSequence(frames,fields(),5,graph)
  assert.equal(result.eventCount,1)
  assert.equal(result.overlayCount,3)
  assert.deepEqual(result.steps.map(r=>r.passed),[1,2,3,1,1,1,3])
  assert.equal(checkGraphSequence(frames,fields(),5,graph,[[.5,.5],[1,.5],[1,1]])[0].eventCount,0)
  assert.ok(canKeepCanvas(graph))
  assert.ok(!canKeepCanvas({...graph,source:'rtsp://camera.invalid'}))
  assert.ok(!canKeepCanvas({...graph,other:{token:'fake'}}))
})
test('regions are finite, bounded polygons without crossing edges',()=>{
  assert.ok(validPolygon([[0,0],[1,0],[1,1],[0,1]]))
  assert.ok(!validPolygon([[0,0],[1,1],[1,0],[0,.5]]))
  assert.ok(!validPolygon([[0,0],[0,.5],[0,1]]))
  assert.ok(!validPolygon([[0,0],[3,0],[0,1]]))
})
test('chip stages count completed steps independent of training epochs',()=>{
  const run={state:'compiling',plan:{target:'BM1684X'},evidence:{chipStage:'model_deploy'}}
  assert.equal(chipProgress(run).done,2)
  assert.equal(chipProgress({...run,state:'queued'}).done,0)
  assert.equal(chipProgress({...run,state:'compile_failed'}).done,2)
  assert.equal(chipProgress({...run,state:'ready',evidence:{bmodel:'done'}}).done,4)
  assert.equal(chipProgress({...run,plan:{target:'ONNX'}}),null)
})
