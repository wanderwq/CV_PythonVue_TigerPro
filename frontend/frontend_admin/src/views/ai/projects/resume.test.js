import test from 'node:test'
import assert from 'node:assert/strict'
import {projectTarget, loadIntent, keepIntent, forgetIntent} from './resume.js'

const user = {userInfo:{id:8}, contextOrgId:2}
const projects = [{id:44}]
const workspace = {until:5,projects}

test('legacy dataset, annotation and application entries preserve context without replacing explicit projects', () => {
  for (const name of ['aiTraining','aiApplications']) {
    const route = {name, query:{tab:'annotate'}}
    assert.equal(projectTarget(user, route, workspace).query.project,44)
    assert.equal(projectTarget(user, {...route,query:{project:'9'}}, workspace).name, 'home')
    assert.equal(projectTarget(user, {...route,query:{project:'44'}}, workspace), true)
    assert.equal(projectTarget(user,route,{until:5,projects:[{id:1},{id:2}]}).name,'home')
  }
})

test('activation preserves only a named, project-scoped, non-secret destination', () => {
  const storage=new Map()
  globalThis.sessionStorage={setItem:(k,v)=>storage.set(k,v),getItem:k=>storage.get(k),removeItem:k=>storage.delete(k)}
  const route={name:'edgeDeploy',query:{customer:'2',project:'44',app:'abc',version:'3',password:'secret',redirect:'//elsewhere'}}
  assert.equal(projectTarget(user,route,{until:0,projects:[]}).name, 'home')
  assert.doesNotMatch([...storage.values()][0],/secret|elsewhere/)
  assert.equal(loadIntent(user,projects,projects[0]).target.query.app,'abc')
  assert.equal(loadIntent({...user,contextOrgId:3},projects,projects[0]),null)
  assert.equal(loadIntent(user,[],null).unavailable,true)
  forgetIntent(user)
  assert.equal(loadIntent(user,projects,projects[0]),null)
  keepIntent(user,{name:'login',query:{}})
  assert.equal(storage.size,0)
  delete globalThis.sessionStorage
})

test('only a complete scoped hardware order survives activation',()=>{
  const cache=new Map()
  globalThis.sessionStorage={setItem:(k,v)=>cache.set(k,v),getItem:k=>cache.get(k),removeItem:k=>cache.delete(k)}
  const order='b'.repeat(32), query={order,project:'44',customer:'2'}
  keepIntent(user,{name:'edgeDevices',query})
  assert.equal(loadIntent(user,projects,projects[0]).target.query.order,order)
  for(const invalid of [{...query,project:undefined},{...query,order:'bad'}, {...query,order:[order]}]){
    keepIntent(user,{name:'edgeDevices',query:invalid})
    assert.equal(loadIntent(user,projects,projects[0]),null)
  }
  keepIntent(user,{name:'aiTraining',query})
  assert.equal(loadIntent(user,projects,projects[0]).target.query.order,undefined)
  delete globalThis.sessionStorage
})
