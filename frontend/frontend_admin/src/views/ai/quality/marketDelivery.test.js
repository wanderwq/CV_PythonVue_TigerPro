import test from 'node:test'
import assert from 'node:assert/strict'
import {matchesPermission} from '../../../utils/organizationContext.js'
import {marketDelivery} from './marketDelivery.js'

const project = {id:4, org:8104, manage:true}
const roles = {market:true}
const user = (owned=['ai:edge:list','ai:edge:deliver'], contextOrgId=8104) =>
  ({contextOrgId, hasPerm:key=>matchesPermission(owned,key)})
const acquired = {entry:{state:'acquired'}, app:{ID:'p5-native-yolov5',Version:1,Contract:{Digest:'a'.repeat(64)}}}

test('the shelf link stays within the active project and carries no version or order', () => {
  assert.deepEqual(marketDelivery(user(), {...project, app:'candidate', device:20}, roles),
    {name:'edgeDeploy', query:{customer:8104,project:4}})
  assert.deepEqual(marketDelivery(user(['*:*:*'],null), {id:5,org:8105,manage:true}, roles),
    {name:'edgeDeploy', query:{customer:8105,project:5}})
})

test('shelf and release shortcuts both require current organization, ownership, and both permissions', () => {
  for (const item of [undefined,acquired]) {
    for (const p of [null,{...project,manage:false},{...project,id:0},{...project,org:undefined}])
      assert.equal(marketDelivery(user(),p,roles,item),null)
    for (const u of [user([]),user(['ai:edge:deliver']),user(['ai:edge:list']),user(['*:*:*'],8105)])
      assert.equal(marketDelivery(u,project,roles,item),null)
    assert.equal(marketDelivery(user(),project,{market:false},item),null)
  }
})

test('only an acquired, intact version gets a preselected delivery target', () => {
  for (const state of ['candidate','listed','pending','rejected','retired'])
    assert.equal(marketDelivery(user(),project,roles,{...acquired,entry:{state}}),null)
  assert.equal(marketDelivery(user(),project,roles,{...acquired,error:'invalid'}),null)
  assert.equal(marketDelivery(user(),project,roles,{...acquired,app:{...acquired.app,Contract:null}}),null)
  assert.equal(marketDelivery(user(),project,roles,{...acquired,app:{...acquired.app,Version:0}}),null)
  assert.deepEqual(marketDelivery(user(),project,roles,acquired),{
    name:'edgeDeploy',query:{customer:8104,project:4,app:'p5-native-yolov5',version:1}
  })
})
