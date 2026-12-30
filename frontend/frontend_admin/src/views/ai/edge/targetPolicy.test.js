import test from 'node:test'
import assert from 'node:assert/strict'
import {targetPolicy, describeRelease, versionChanges} from './delivery.js'

test('target list preserves signed default order and lock, including phrases and hyphens',()=>{
  const {targets}=targetPolicy('blue car,bus，safety-helmet\nperson',['person','bus'],false)
  assert.deepEqual(targets,{allowed:['blue car','bus','safety-helmet','person'],default:'person,bus',editable:false})
  const basic={ID:'p5-native-sam3',Contract:{Runtime:'se7-native-v1'}}
  const app={...basic,Targets:targets,Contract:{Runtime:'se7-targets-v1'}}
  assert.match(describeRelease(app),/已锁定/)
  assert.match(versionChanges(app,basic).join(' '),/目标词/)
})
test('target selector rejects invalid, duplicate and out-of-range terms',()=>{
  for(const text of ['a,a','a,b ',' a','a,red  bus','a,---','a,Person','a,人','a,'+'x'.repeat(41),
    'a,'+Array.from({length:80},(_,i)=>String(i)).join(',')]){
    assert.ok(targetPolicy(text,['a'],true).issue)
  }
  for(const defaults of [[],['a','a'],['z'],[...'abcdef']])assert.ok(targetPolicy('a,b,c,d,e,f',defaults,true).issue)
  assert.equal(targetPolicy('a,b,c,d,e,f',[...'edcba'],true).targets.default,'e,d,c,b,a')
})
