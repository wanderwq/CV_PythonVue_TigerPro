// The marketplace includes candidates. Only the project delivery page can
// resolve the current, server-authorized shelf for standard and assigned apps.
export function marketDelivery(user, project, roles, item) {
  if (!project?.manage || !roles?.market ||
      !user.hasPerm('ai:edge:list') || !user.hasPerm('ai:edge:deliver')) return null
  const {id, org} = project
  if (!Number.isSafeInteger(id) || id < 1 || !Number.isSafeInteger(org) || org < 1 ||
      (user.contextOrgId != null && user.contextOrgId !== org)) return null
  const query = {customer:org, project:id}
  if (item !== undefined) {
    const app = item?.app
    if (item?.entry?.state !== 'acquired' || item.error || !app?.Contract?.Digest ||
        !app.ID || !Number.isSafeInteger(app.Version) || app.Version < 1) return null
    Object.assign(query, {app:app.ID, version:app.Version})
  }
  return {name:'edgeDeploy', query}
}
