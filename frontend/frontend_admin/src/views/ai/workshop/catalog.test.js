import test from 'node:test'
import assert from 'node:assert/strict'
import { byExample, stateOf, target, exampleLabel } from './catalog.js'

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
test('only strong person embeddings and vehicles go to cross-camera sessions', () => {
  for (const modelKey of ['osnet-x1-0','clip-reid-person','fastreid-osnet']) {
    assert.equal(target({task:'person-reid',modelKey}),'mtmc')
  }
  assert.equal(target({task:'person-reid',modelKey:'opencv-person-reid-youtu'}),'reid')
  assert.equal(target({task:'vehicle-reid',modelKey:'clip-reid-vehicle'}),'mtmc')
})
test('real examples appear first', () => {
  const rows = [{id:3},{id:2,example:{}},{id:1,state:'可测试'}]
  assert.deepEqual(rows.sort(byExample).map(r=>r.id),[2,1,3])
})

test('non-visual results never invent object counts', () => {
  assert.equal(exampleLabel({count:3}),'3 个目标')
  assert.equal(exampleLabel({caption:'合成音频', count:null}),'合成音频')
  assert.equal(exampleLabel({caption:'9 行文字', count:9}),'9 行文字')
})
