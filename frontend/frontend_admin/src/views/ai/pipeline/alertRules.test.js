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
