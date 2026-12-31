import test from 'node:test'
import assert from 'node:assert/strict'
import { rememberProject, recentProjects, preferredProject } from './history.js'

test('resume is scoped to both user and organization and rechecks visible IDs', () => {
  const storage = new Map()
  globalThis.sessionStorage = { getItem:k => storage.get(k), setItem:(k,v) => storage.set(k,v) }
  const user = { userInfo:{ id:7 }, contextOrgId:1 }
  const visible = [{id:1},{id:2}]
  rememberProject(user, 2, 3)
  assert.deepEqual(recentProjects(user,visible)[0], {id:2,lastTab:3})
  assert.deepEqual(recentProjects(user,[visible[0]]), [{id:1,lastTab:0}])
  for (const other of [{ ...user, contextOrgId:2 },{ ...user, userInfo:{id:8} }])
    assert.deepEqual(recentProjects(other,visible)[0], {id:1,lastTab:0})
  delete globalThis.sessionStorage
})

test('only single projects or a previously confirmed, still accessible project are selected', () => {
  const storage = new Map()
  globalThis.sessionStorage = { getItem:k => storage.get(k), setItem:(k,v) => storage.set(k,v) }
  const user = {userInfo:{id:7}, contextOrgId:3}
  const projects = [{id:1},{id:2},{id:3}]
  assert.equal(preferredProject(user, []), null)
  assert.equal(preferredProject(user, projects), null)
  assert.equal(preferredProject(user, projects.slice(0,1)), projects[0])
  rememberProject(user, 3, 1)
  assert.equal(preferredProject(user, projects), projects[2])
  assert.equal(preferredProject(user, projects.slice(0,2)), null)
  assert.equal(preferredProject({...user,contextOrgId:4}, projects), null)
  delete globalThis.sessionStorage
})

test('new browser sessions resume only their own authorized project', () => {
  const saved = new Map()
  globalThis.localStorage = { getItem:k => saved.get(k), setItem:(k,v) => saved.set(k,v) }
  const user = {userInfo:{id:7}, contextOrgId:3}
  const projects = [{id:1},{id:2},{id:3}]
  rememberProject(user, 3, 2)
  assert.equal(preferredProject(user, projects), projects[2])
  assert.equal(preferredProject(user, projects.slice(0,2)), null)
  assert.equal(preferredProject({...user, contextOrgId:4}, projects), null)
  assert.equal(preferredProject({...user, userInfo:{id:8}}, projects), null)
  delete globalThis.localStorage
})

import { observeProject, switchDestination } from './history.js'
test('switching only permits a visible project and never carries old device, version or order details',()=>{
  const visible=[{id:2},{id:3}]
  const query={customer:'8',project:'2',app:'old',version:'4',order:'1'.repeat(32),dataset:'30',resume:'1',device:'old'}
  for(const name of ['edgeDeploy','edgeDevices','edgeTasks'])
    assert.deepEqual(switchDestination({name,query},8,3,visible),{name,query:{customer:8,project:3}})
  for(const name of ['home','resources','aiBuilds','aiTraining','aiProjects','publications','aiApplications'])
    assert.deepEqual(switchDestination({name,query},8,3,visible),{name,query:{project:3}})
  assert.deepEqual(switchDestination({name:'unrelated',query},8,3,visible),{name:'home',query:{project:3}})
  assert.equal(switchDestination({name:'home'},8,4,visible),null)
})
test('header selection follows scoped page changes and detaches after logout',()=>{
  const seen=[]
  const user={contextOrgId:1,userInfo:{id:10}}
  const stop=observeProject(user,id=>seen.push(id))
  rememberProject({...user,contextOrgId:2},2,0)
  rememberProject({...user,userInfo:{id:11}},2,0)
  rememberProject(user,3,0)
  stop()
  rememberProject(user,1,0)
  assert.deepEqual(seen,[3])
})

test('SOP project switching preserves the report range without replaying old details', () => {
  const visible = [{id:2},{id:3}]
  const route = {name:'enterpriseSop',query:{project:'2',mode:'test',order:'foo',tab:'sop'}}
  assert.deepEqual(switchDestination(route,8,3,visible),{name:route.name,query:{project:3,mode:'test'}})
  assert.equal(switchDestination(route,8,4,visible),null)
  delete route.query.mode
  assert.deepEqual(switchDestination(route,8,3,visible),{name:route.name,query:{project:3}})
})
