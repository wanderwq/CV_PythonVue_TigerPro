import test from 'node:test'
import assert from 'node:assert/strict'
import { rememberProject, recentProjects } from './history.js'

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
