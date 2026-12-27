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
