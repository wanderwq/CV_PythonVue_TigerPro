import test from 'node:test'
import assert from 'node:assert/strict'
import { maxStep, scores, allPages, guideStart } from './flow.js'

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

test('explicit datasets take precedence over history, never pick the first dataset by accident', () => {
  const ds = [{id:1,status:'ready'}, {id:2,status:'ready'}, {id:3,projectId:9}, {id:4,status:'draft'}]
  const saved = {datasetId:1,jobId:99,step:4}
  assert.deepEqual(guideStart(ds,'2',saved),{dataset:ds[1],jobId:null,step:2})
  assert.deepEqual(guideStart(ds,undefined,saved),{dataset:ds[0],jobId:99,step:4})
  assert.equal(guideStart(ds,'4',saved).step,0)
  for (const id of ['3','99','',undefined]) assert.equal(guideStart(ds,id,null).dataset,undefined)
  assert.equal(guideStart(ds,'99',saved).dataset,undefined)
})
test('annotation lists include later pages and retain project scope', async () => {
  const result = await allPages(async ({pageNum,projectId}) => {
    assert.equal(projectId,2)
    return {data:{rows:[pageNum],total:3}}
  },2)
  assert.deepEqual(result,[1,2,3])
})
