import test from 'node:test'
import assert from 'node:assert/strict'
import { byExample, stateOf, target } from './catalog.js'

test('runtime and availability gate testing', () => {
  const row = {id:1,status:'0',task:'object-detection'}
  const ids = new Set([1])
  assert.equal(stateOf(row,ids),'可测试')
  assert.equal(stateOf(row,new Set()),'待准备')
  assert.equal(stateOf({...row,status:'1'},ids),'已停用')
  assert.equal(stateOf({...row,runtimeReady:false},ids),'环境未就绪')
  assert.equal(stateOf({...row,task:'other'},ids),'暂无测试页')
  assert.equal(target({task:'text-to-speech'}),'tts')
  assert.equal(target({task:'pose-estimation'}),'pose')
})
test('real examples appear first', () => {
  const rows = [{id:3},{id:2,example:{}},{id:1,state:'可测试'}]
  assert.deepEqual(rows.sort(byExample).map(r=>r.id),[2,1,3])
})
