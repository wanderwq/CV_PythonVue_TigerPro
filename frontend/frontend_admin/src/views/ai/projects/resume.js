import { preferredProject } from './history.js'

// Only persist route names and small, non-secret identifiers. Never store a raw redirect.
const destinations = {
  aiTraining:'数据与标注', aiApplications:'应用管理', aiProjects:'项目中心',
  aiBuilds:'模型训练与构建', resources:'资源中心', publications:'应用发布',
  edgeDeploy:'下发应用', edgeTasks:'任务状态', edgeDevices:'盒子管理', aiPipeline:'应用编排'
}
const keys = ['project','customer','app','version','model','dataset','datasetId','jobId','device','tab','kind']
const storageKey = store => ['customer-intent',store.userInfo.id,store.contextOrgId].join('/')

function clean(store, route) {
  if (!Object.hasOwn(destinations, route?.name)) return null
  const query = {}
  for (const k of keys) {
    const value = route.query?.[k]
    if (value === undefined) continue
    if (typeof value !== 'string' || !/^[\w.-]{1,100}$/.test(value)) return null
    if ((k === 'customer' && value !== String(store.contextOrgId))
        || (k === 'project' && !/^[1-9]\d*$/.test(value))) return null
    query[k] = value
  }
  if (route.query?.order != null && ['edgeDevices','edgeTasks','edgeDeploy'].includes(route.name)) {
    const order = route.query.order
    if (!query.project || typeof order !== 'string' || !/^[a-fA-F0-9]{32}$/.test(order)) return null
    query.order = order.toLowerCase()
  }
  return {name:route.name,query}
}

export function keepIntent(store, route) {
  try {
    const target = clean(store, route)
    if (target) sessionStorage.setItem(storageKey(store), JSON.stringify(target))
    else forgetIntent(store)
  } catch { /* Private browsing: the user can still select a route on the home page. */ }
}
export function forgetIntent(store) {
  try { sessionStorage.removeItem(storageKey(store)) } catch {}
}
export function loadIntent(store, visible, project) {
  try {
    const target = clean(store, JSON.parse(sessionStorage.getItem(storageKey(store))))
    if (!target) return null
    if (target.query.project && !visible.some(p => String(p.id) === target.query.project))
      return { unavailable:true }
    if (!target.query.project && !project) return null
    if (!target.query.project) target.query.project = project.id
    return {target, label:destinations[target.name]}
  } catch { return null }
}

export function projectTarget(store, to, workspace) {
  if (!workspace.until) {
    keepIntent(store, to)
    return {name:'home',replace:true}
  }
  // Existing direct links to unassigned legacy jobs and datasets must still work.
  if (!['aiTraining', 'aiApplications'].includes(to.name)) return true
  if (to.query.project != null) {
    if (workspace.projects.some(p => String(p.id) === to.query.project)) return true
    keepIntent(store, to)
    return {name:'home', replace:true}
  }
  if (to.query.datasetId || to.query.jobId) return true
  const project = preferredProject(store, workspace.projects)
  if (!project) {
    keepIntent(store, to)
    return {name:'home', replace:true}
  }
  return {name:to.name, query:{...to.query,project:project.id},replace:true}
}
