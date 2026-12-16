import test from 'node:test'
import assert from 'node:assert/strict'
import { maxStep, scores } from './flow.js'

test('only a matching completed job with weights reaches evaluation', () => {
  const ds = {id:4,status:'ready'}
  const job = {datasetId:4,status:'done',outputWeightPath:'best.pt'}
  assert.equal(maxStep(null,job),0)
  assert.equal(maxStep({...ds,status:'draft'},job),1)
  assert.equal(maxStep(ds,job,true),1)
  assert.equal(maxStep(ds),2)
  assert.equal(maxStep(ds,{...job,status:'running'}),2)
  assert.equal(maxStep(ds,{...job,datasetId:5}),2)
  assert.equal(maxStep(ds,{...job,outputWeightPath:null}),2)
  assert.equal(maxStep(ds,job),3)
})
test('show real zero scores, distinguish absent and invalid metrics', () => {
  const metrics = scores({'metrics/mAP50(B)':0,'mAP50-95':0.73219,recall:'n/a'})
  assert.deepEqual(metrics.map(([,v]) => v),['0.0000','0.7322','—','—'])
})
