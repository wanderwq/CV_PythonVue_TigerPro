import test from 'node:test'
import assert from 'node:assert/strict'
import {mapIssue, roles, sequence, timeIssue, versionDraft} from './packingSop.js'
import {presets} from './authoring.js'

const spec = () => ({
  kind:'packing', schema:1, order:'either', optionalManual:false, minFps:5,
  stableMs:400, stepSeconds:15, cycleSeconds:60,
  labels:Object.fromEntries(roles.map(([key,label]) => [key,label]))
})

test('the packing template shows a rule-derived sequence and required manual',()=>{
  assert.ok(presets.some(p => p.id==='packing'))
  const sop = spec()
  assert.deepEqual(sequence(sop), ['开箱入位','主件','配件包 / 说明书 · 可换序','合盖','贴标','出件'])
  sop.order = 'manual-first'
  sop.optionalManual = true
  assert.deepEqual(sequence(sop).slice(2,4), ['说明书（可选）','配件包'])
  sop.order = 'kit-first'
  assert.deepEqual(sequence(sop).slice(2,4), ['配件包','说明书（可选）'])
})

test('draft identity covers SOP and ordinary publications retain their original wire format',()=>{
  const v = {id:1, fields:{}, generation:4, sop:null}
  assert.deepEqual(versionDraft(v), {fields:{}})
  v.sop=spec()
  const previous=JSON.stringify(versionDraft(v))
  v.sop.labels.empty='空托盘'
  assert.notEqual(JSON.stringify(versionDraft(v)), previous)
  assert.deepEqual(Object.keys(versionDraft(v)), ['fields','sop'])
})

test('missing and duplicate roles block a complete mapping even for an optional manual',()=>{
  const sop=spec()
  const labels=Object.values(sop.labels)
  assert.equal(mapIssue(sop,labels),'')
  sop.optionalManual=true
  sop.labels.manual=''
  assert.match(mapIssue(sop,labels),/说明书/)
  sop.labels.manual=sop.labels.main
  assert.match(mapIssue(sop,labels),/重复/)
  assert.match(mapIssue(spec(),labels.slice(0,-1)),/空槽/)
  assert.ok(mapIssue(sop,[]))
})

test('timings require integer limits including minimum stable interval',()=>{
  const sop = spec()
  assert.equal(timeIssue(sop),'')
  for(const changes of [{stableMs:199},{stableMs:undefined},{cycleSeconds:86401},{stepSeconds:1.5}])
    assert.ok(timeIssue({...sop, ...changes}))
})

test('review settings survive save and can be removed without changing the legacy wire format',()=>{
  const row={fields:{},verification:{question:'是否有人？',editable:false,version:1,digest:'a'.repeat(64)}}
  assert.deepEqual(versionDraft(row),row)
  assert.deepEqual(versionDraft({...row,verification:null}),{fields:{}})
})
