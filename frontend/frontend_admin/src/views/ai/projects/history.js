// Store identifiers only. Resolve names and access again from the current server response.
const key = store => ['projects', store.userInfo?.id, store.contextOrgId ?? 'platform'].join('/')
export const validTab = value => /^[0-5]$/.test(String(value)) ? Number(value) : 0

function history(store) {
  try {
    const rows = JSON.parse(sessionStorage.getItem(key(store)))
    return Array.isArray(rows) ? rows.filter(r => Number.isSafeInteger(r?.id)) : []
  } catch { return [] }
}

export function rememberProject(store, id, tab) {
  const rows = [{ id, tab: validTab(tab) }, ...history(store).filter(p => p.id !== id)]
  try { sessionStorage.setItem(key(store), JSON.stringify(rows.slice(0, 12))) } catch {}
}

export function recentProjects(store, visible) {
  const rows = history(store)
  const ids = new Map(visible.map(p => [p.id, p]))
  return [...new Set([...rows.map(r => r.id), ...ids.keys()])]
    .filter(id => ids.has(id)).slice(0, 3)
    .map(id => ({ ...ids.get(id), lastTab: validTab(rows.find(r => r.id === id)?.tab) }))
}
