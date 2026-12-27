// Catalog visibility is distinct from a current project's right to deploy a release.
export function recommendations(catalog, imports, classes, search='') {
  const authorized = new Set(imports.map(a => a.publicId).filter(Boolean))
  const terms = classes.map(c => c.toLocaleLowerCase().trim()).filter(Boolean)
  const query = search.trim().toLocaleLowerCase()
  return catalog.map(m => {
    const text = [m.name, m.category, m.key].join(' ').toLocaleLowerCase()
    const hits = terms.filter(term => text.includes(term))
    return {...m, hits, granted:authorized.has(m.id), matches:text.includes(query)}
  }).filter(m => m.matches).sort((a,b) =>
    Number(b.granted)-Number(a.granted) || b.hits.length-a.hits.length || a.id-b.id)
}

export function modelDestination(project, result) {
  if (!Number.isInteger(result.release) || result.release <= 0) return null
  const name = {wizard:'publications', build:'aiBuilds'}[result.action]
  return name ? {name,query:{project,model:result.release}} : null
}
