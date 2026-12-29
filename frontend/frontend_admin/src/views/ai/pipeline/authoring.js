// IDs in a link are constraints, not hints. Never substitute a different release.
export function requestedItem(items, id) {
  if (!/^\d+$/.test(String(id)) || Array.isArray(id)) return null
  return items.find(item => item.id === Number(id)) || null
}

export function deliveredAppQuery(delivery, catalog) {
  if (!delivery.active || !delivery.rights.includes('deploy')) return null
  const {target: project, customer, version} = delivery
  const match = catalog.filter(a => a.Contract && a.Policy?.Grant === delivery.id &&
    a.Policy.Customer === customer && a.Policy.Project === project && a.Version === version)
  return match.length === 1 ? {project, customer, app: match[0].ID, version} : null
}

export function quotaHint(state) {
  const limit = state?.Limits?.Hours
  if (limit === -1) return '训练卡时不限'
  const used = state?.Hours ?? state?.Used?.Hours
  if (![limit,used].every(Number.isFinite)) return '可用卡时请在套餐与用量中核对'
  const available = limit - used - (state.Reserved?.Hours ?? 0)
  return available < 0 ? '已用与预留合计超出上限，请核对明细' :
    '当前可用 ' + (available > 0 && available < .001 ? '不足 0.001' : Number(available.toFixed(3))) + ' 卡时'
}

export const presets = [
  {id:'packing', title:'包装齐套 SOP', hint:'按件检查漏步、错序和耗时，提醒补做并保留返工记录。'},
  {id:'detect', title:'目标检测', hint:'画面出现指定目标时提醒，可在现场限定区域。'},
  {id:'crowd', title:'聚集提醒', hint:'默认同时出现 3 个及以上目标时提醒。'},
  {id:'count', title:'目标计数', hint:'统计指定区域中的目标，适合出入口和工位。'},
  {id:'line', title:'越线提醒', hint:'默认检测跨越画面中央水平线的目标。'}
]

export function presetFields(base, preset) {
  const fields = JSON.parse(JSON.stringify(base))
  const mode = {line:2, crowd:3, count:4}[preset]
  if (!mode) return fields
  const rule = (Min, Max, Default) => ({Min, Max, Default, Editable:true})
  fields.Advanced = {...fields.Advanced, Mode:rule(1,4,mode)}
  if (mode === 3) fields.Advanced.MinObjects = rule(1,300,3)
  if (mode === 2) fields.Advanced.LineY = rule(0,100,50)
  return fields
}

export function draftKey(user, project, revision) {
  return ['application-wizard',user.userInfo?.id,user.contextOrgId ?? 'platform',project,revision].join('/')
}

export function readDraft(key) {
  try { return JSON.parse(sessionStorage.getItem(key)) } catch { return null }
}

export function writeDraft(key, value) {
  try {
    if (value == null) sessionStorage.removeItem(key)
    else sessionStorage.setItem(key,JSON.stringify(value))
    return true
  } catch { return false }
}

// A wizard edits the field contract, never the DAG. Do not flatten an advanced graph.
export function advancedReason(dag) {
  const expected = ['source.rtsp','detect.yolo','logic.alert','sink.db','sink.overlay']
  const seen = new Map()
  for (const node of dag.nodes) {
    if (!expected.includes(node.type) || [...seen.values()].includes(node.type))
      return '自定义节点 ' + node.id + '（' + node.type + '）'
    seen.set(node.id, node.type)
  }
  if (seen.size !== expected.length) return '节点与标准模板不同'
  const links = new Set(['source.rtsp:detect.yolo','detect.yolo:logic.alert','logic.alert:sink.db','logic.alert:sink.overlay'])
  for (const edge of dag.edges) {
    const [a,b] = Array.isArray(edge) ? edge : [edge.source || edge.from, edge.target || edge.to]
    if (!links.delete(seen.get(a)+':'+seen.get(b))) return '自定义连线 ' + a + ' → ' + b
  }
  return links.size ? '部分模板连线已被删除' : ''
}

// Cloud test is a single image, never an attempt to connect to an edge camera.
export function detectionSample(projectId, releaseId, confidence) {
  return {projectId, nodes:[
    {id:'input', type:'source.rtsp', config:{cameraId:1}},
    {id:'model', type:'detect.yolo', config:{releaseId, conf:confidence/100, sampleFps:5}},
    {id:'output', type:'sink.overlay', config:{}}
  ], edges:[['input','model'],['model','output']]}
}

// A recovery copy is session-bound and limited to project graphs without
// credentials, network endpoints or embedded images.
export function canKeepCanvas(dag){
  const safeTypes=new Set(['source.rtsp','detect.yolo','logic.alert','logic.classes','track.bytetrack','sink.overlay','sink.db'])
  if(!Number.isSafeInteger(dag?.projectId)||!dag.nodes?.every(n=>safeTypes.has(n.type)))return false
  const json=JSON.stringify(dag)
  return json.length<500000&&!/(?:[a-z][a-z0-9+.-]*:\/\/|data:image|"(?:[^"]*(?:secret|password|credential|token|apikey|webhook|address|url|uri|mqtt|base64|path)[^"]*)"\s*:)/i.test(json)
}

export function previewFailure(error){
  if(['ECONNABORTED','ETIMEDOUT'].includes(error?.code)||[502,504].includes(error?.response?.status)){
    return '预览等待超时，请稍后重试。连续超时请联系管理员检查推理服务。'
  }
  return error?.response?.data?.message||'暂时无法预览，请检查模型权限和图片后重试。'
}
