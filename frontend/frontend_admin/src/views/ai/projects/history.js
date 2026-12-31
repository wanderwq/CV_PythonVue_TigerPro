// Store identifiers only. Resolve names and access again from the current server response.
const key = store => ['projects', store.userInfo?.id, store.contextOrgId ?? 'platform'].join('/')
export const validTab = value => /^[0-5]$/.test(String(value)) ? Number(value) : 0

function history(store) {
  for (const area of ['sessionStorage', 'localStorage']) {
    try {
      const rows = JSON.parse(globalThis[area].getItem(key(store)))
      if (Array.isArray(rows)) return rows.filter(r => Number.isSafeInteger(r?.id) && r.id > 0)
    } catch { /* Storage may be blocked by the browser. */ }
  }
  return []
}

const listeners = new Set()
export function observeProject(store, receive) {
  const scope = key(store)
  const listener = (source, id) => { if (source === scope) receive(id) }
  listeners.add(listener)
  return () => listeners.delete(listener)
}

export function rememberProject(store, id, tab) {
  if (!Number.isSafeInteger(id) || id < 1) return
  const rows = [{ id, tab: validTab(tab) }, ...history(store).filter(p => p.id !== id)]
  for (const area of ['sessionStorage', 'localStorage']) {
    try { globalThis[area].setItem(key(store), JSON.stringify(rows.slice(0, 12))) } catch {}
  }
  for (const listener of listeners) listener(key(store), id)
}

// Switching projects is a new entry, never a replay of another project's detail URL.
export function switchDestination(route, customer, id, visible) {
  if (!visible.some(project => project.id === id)) return null
  if (route.name === 'enterpriseSop') {
    return { name:route.name, query:{ project:id, ...(route.query?.mode==='test'?{mode:'test'}:{}) } }
  }
  const projectPages = ['home','aiTraining','aiBuilds','aiProjects','resources','publications','aiApplications']
  const edge = ['edgeDeploy','edgeDevices','edgeTasks'].includes(route.name)
  return {
    name:edge || projectPages.includes(route.name) ? route.name : 'home',
    query:edge ? { customer, project:id } : { project:id }
  }
}

export function recentProjects(store, visible) {
  const rows = history(store)
  const ids = new Map(visible.map(p => [p.id, p]))
  return [...new Set([...rows.map(r => r.id), ...ids.keys()])]
    .filter(id => ids.has(id)).slice(0, 3)
    .map(id => ({ ...ids.get(id), lastTab: validTab(rows.find(r => r.id === id)?.tab) }))
}

// Resolve the last explicit choice against a fresh permission-filtered list.
// Never select a random project when there are multiple possible destinations.
export function preferredProject(store, visible) {
  if (visible.length === 1) return visible[0]
  const byId = new Map(visible.map(p => [p.id, p]))
  for (const {id} of history(store)) {
    if (byId.has(id)) return byId.get(id)
  }
  return null
}
