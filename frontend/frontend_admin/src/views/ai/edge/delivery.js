// Drafts are hints, not permissions. Only restore identifiers in this user/project.
function draftStorage(){
  try{return globalThis.localStorage||globalThis.sessionStorage}catch{return globalThis.sessionStorage}
}
const storageKey=(store,customer,project)=>['delivery-v48',store.userInfo?.id,customer,project].join('/')
// Keep a strict allowlist: the same dialog also handles registration and offline files.
const safeID=id=>typeof id==='string'&&/^[\w.:-]{1,128}$/.test(id)&&!/^(PAIR|E4|C4)-/i.test(id)
function draftFields(d){
  if(!d||!safeID(d.app)||!Number.isSafeInteger(d.version)||!Array.isArray(d.targets)||!d.allocation)return null
  const targets=[...new Set(d.targets.filter(safeID))]
  const allocation=Object.fromEntries(targets.filter(id=>Number.isSafeInteger(d.allocation[id])).map(id=>[id,d.allocation[id]]))
  const clean={app:d.app,version:d.version,targets,allocation}
  if(Array.isArray(d.requests))clean.requests=d.requests.filter(safeID)
  if('offline' in d)clean.offline=d.offline===true
  // Unix seconds. Unknown or malformed schedules must never become immediate delivery.
  if('due' in d)clean.due=Number.isSafeInteger(d.due)&&d.due>=0&&d.due<=8640000000000?d.due:-1
  return clean
}
export function readDraft(store,customer,project){
  try{
    const k=storageKey(store,customer,project)
    const storage=draftStorage()
    const d=JSON.parse(storage.getItem(k)??sessionStorage.getItem(k))
    return draftFields(d)
  }catch{return null}
}
export function writeDraft(store,customer,project,d){
  try{
    const k=storageKey(store,customer,project)
    const storage=draftStorage()
    if(!d)storage.removeItem(k)
    else {
      const clean=draftFields(d)
      if(!clean)return false
      storage.setItem(k,JSON.stringify(clean))
    }
    if(storage!==globalThis.sessionStorage)sessionStorage.removeItem(k)
    return true
  }catch{ return false }
}
export function matchRelease(catalog,app,version){
  return catalog.find(a=>a.Contract&&a.ID===app&&String(a.Version)===String(version))
}
export function restoreTargets(boxes,app,draft){
  const targets=[],invalid=[],allocation={}
  for(const id of draft.targets){
    const b=boxes.find(b=>b.ID===id)
    const n=draft.allocation[id],current=b?.Apps[app.ID]
    if(!b||b.Chip!==app.Chip||current?.Version>app.Version||
       !Number.isInteger(n)||n<Math.max(1,current?.Streams||1)||n>b.Capacity){
      invalid.push(id)
      continue
    }
    targets.push(id)
    allocation[id]=n
  }
  return {targets,invalid,allocation}
}

export function resumeDelivery(boxes,app,draft,nodes={}){
  if(draft?.app===app.ID&&draft.version===app.Version){
    const due=draft.due??0
    return {...restoreTargets(boxes,app,draft),offline:!due&&draft.offline===true,due}
  }
  // Only a new selection may preselect the sole compatible box.
  const box=boxes[0], node=nodes[box?.ID]
  const targets=boxes.length===1&&box.Chip===app.Chip&&!node?.pending&&!node?.frozen?[box.ID]:[]
  return {targets,invalid:[],allocation:{},offline:false,due:0}
}
export function scheduleBlocked(due,offline,now){
  return due!==0&&(offline||!Number.isSafeInteger(due)||due<=now)
}

export function releaseEstimate(apps,refs){
  const removed=new Map()
  for(const app of apps)for(const m of app.Models)removed.set(m,(removed.get(m)||0)+1)
  const result={released:[],shared:[],unknown:[]}
  for(const [m,n] of removed){
    const t=refs?.[m]
    if(!Number.isInteger(t)||t<n)result.unknown.push(m)
    else if(n===t)result.released.push(m)
    else result.shared.push(m)
  }
  return result
}
export function impactLabel(row){
  const type={tasks:'任务',services:'服务',patrols:'巡检'}[row.group]||'依赖'
  return type+' · '+row.name+(row.begin&&row.end?'（'+row.begin+' – '+row.end+(row.end<row.begin?' 次日':'')+'）':'')
}
export function quoteChanges(old,next){
  const changes=[]
  for(const [k,n,u] of [['Streams','应用','路'],['Models','模型','个']]){
    const left=x=>x.Limits[k]===-1?'不限':(x.Limits[k]-x.Held[k])+u
    if(left(old)!==left(next))changes.push(n+'可用 '+left(old)+' → '+left(next))
    if(old.Delta[k]!==next.Delta[k])changes.push(n+'新增 '+old.Delta[k]+' → '+next.Delta[k]+u)
  }
  for(const r of next.Rows){
    const before=old.Rows.find(o=>o.Device===r.Device)
    if(!before||['Accepted','CurrentVersion','Current','Impact','Added','Covered','Seq','LocalRevision','Reason'].some(k=>JSON.stringify(before[k])!==JSON.stringify(r[k])))
      changes.push((r.Name||r.Device.slice(-6))+' 的版本、依赖或可用状态变化')
  }
  if(next.Digest!==old.Digest)changes.push('应用发布内容已更新')
  return changes
}
export function describeRelease(a){
  const f=a.Contract||{}, native=a.ID.split('p5-native-')[1]
  if(native==='sam3-seg')return '按目标词分割物体轮廓，适合区分相邻目标。'
  if(native==='sam3')return '按现场输入的目标词查找物体，用检测框标出位置。'
  if(native==='yolov5')return '快速定位常见目标，适合入口人员、车辆等实时检测。'
  if(native?.startsWith('vlm'))return '使用外接视觉模型复核画面，在现场配置巡检服务。'
  const mode=f.Advanced?.Mode?.Default
  return ({2:'越线提醒，跟踪目标是否穿过指定水平线。',3:'聚集提醒，同时出现至少 '+(f.Advanced?.MinObjects?.Default||2)+' 个目标时触发。',4:'目标计数，统计指定区域中的检测目标。'})[mode]||'识别模型支持的目标，在画面中标注位置与类别。'
}
export function versionChanges(a,b){
  if(!b)return []
  const fields=['Confidence','Interval','Region','Advanced','Runtime']
  const labels=['置信度','告警间隔','检测区域','告警规则','运行引擎']
  const rows=fields.flatMap((k,i)=>{
    const prev=b.Contract[k],next=a.Contract[k]
    if(JSON.stringify(prev)===JSON.stringify(next))return []
    const value=v=>v?.Default??'未设置'
    return [labels[i]+(next?.Default!==prev?.Default?' '+value(prev)+' → '+value(next):'已调整')]
  })
  if(a.Chip!==b.Chip)rows.push('适配芯片 '+b.Chip+' → '+a.Chip)
  if(JSON.stringify(a.Models)!==JSON.stringify(b.Models))rows.push('模型依赖已变化')
  if(!rows.length)rows.push(a.Contract.Digest===b.Contract.Digest?'主要配置一致':'发布内容已更新，模型编号和开放参数保持一致')
  return rows
}
