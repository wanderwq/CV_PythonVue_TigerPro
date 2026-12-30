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
  if(typeof d.binding==='string'&&/^[a-f0-9]{32}$/.test(d.binding))clean.binding=d.binding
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

// Existing requests are authoritative. A matching publication alone is not a match.
export function matchingOrders(draft,jobs,actor){
  if(!draft||!actor)return []
  const exact=draft.requests?.length
  return jobs.filter(j=>j.op==='deploy'&&j.appId===draft.app&&j.version===draft.version&&
    String(j.author)===String(actor)&&draft.targets.includes(j.device)&&
    (exact?draft.requests.includes(j.id):['preparing','queued','offline','sent'].includes(j.state)))
}
export function remainingDraft(draft,submitted){
  const targets=draft.targets.filter(id=>!submitted.includes(id))
  if(!targets.length)return null
  return {...draft,targets,requests:[],allocation:Object.fromEntries(targets.map(id=>[id,draft.allocation[id]]))}
}
export function retryDraft(rows){
  const first=rows[0]
  if(!first||rows.some(j=>j.appId!==first.appId||j.version!==first.version||
      !!j.offline!==!!first.offline||j.due!==first.due))return null
  return {app:first.appId,version:first.version,targets:rows.map(j=>j.device),
    allocation:Object.fromEntries(rows.map(j=>[j.device,j.streams])),offline:!!first.offline,due:first.due??0}
}
export function continueBinding(draft,jobs,boxes,actor){
  if(!actor||!draft?.binding)return null
  const job=jobs.find(j=>j.id===draft.binding&&j.op==='bind'&&String(j.author)===String(actor)&&j.state==='done')
  const box=job&&boxes.find(b=>b.ID===job.device)
  if(!box)return null
  const {binding,...next}=draft
  next.targets=[...new Set([...draft.targets,box.ID])]
  next.allocation={...draft.allocation,[box.ID]:draft.allocation[box.ID]??Math.max(1,box.Apps?.[draft.app]?.Streams||1)}
  return {draft:next,device:box.ID}
}

export function reservationText(job){
  const r=job.reservation
  if(!['bind','unbind','deploy','rollback','uninstall'].includes(job.op))return ''
  if(r?.devices==null)return '本单预留待核对，请刷新或查看套餐明细。'
  if(job.op==='bind')return '设备已预留 '+r.devices+' 台，确认后占用。'
  if(['unbind','uninstall'].includes(job.op))return '原授权仍占用，收到成功回执后按实际释放量返还。'
  return '本单预留 '+r.streams+' 路，'+(r.models.length?'涉及模型 '+r.models.join('、')+'（多单共享时只计一次）。':'无新增模型预留。')
}
export function orderHelp(job){
  if(job.verify)return '回执未到，请核对现场安装记录和连接，保留原订单等待同步，勿重复下发。'
  if(job.state==='offline')return '下载本单离线包交给对应盒子导入，完成后在此上传回执。丢失回执可在盒端重新导出。'
  if(job.state==='preparing')return '请在原订单恢复交付，勿另建订单。'
  if(job.state==='queued')return '请保持盒子联网，领取前可取消订单。'
  if(job.state==='sent')return '盒子已领取，等待执行结果，请保持连接。'
  return ''
}
export function resourceWarnings(r){
  if(!r?.fresh)return ['缺少近期资源数据，请在现场核对存储、内存和运行负载。']
  const warnings=[]
  if(r.availableMiB!=null&&r.componentBytes>r.availableMiB*1024**2)
    warnings.push('整包组件可能超过可用存储，请核对盒端缓存及可用空间。')
  if(r.memoryMiB===0)warnings.push('可用内存不足，请在现场检查并释放内存。')
  if(r.maxStreams>0&&r.activeStreams!=null&&r.warmingStreams!=null&&r.activeStreams+r.warmingStreams>=r.maxStreams)
    warnings.push('当前运行和预热已满，请在现场调整任务后再启动。')
  if(r.detectorMs>160)warnings.push('YOLO 检测折算耗时超过预算，请在现场调整检测频率。')
  if(r.budgetMs>0&&(r.equivalentMs??r.cycleMs)>r.budgetMs)warnings.push('近期推理耗时超过预算，请在现场检查负载。')
  return warnings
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
  for(const r of next.Rows){
    const prior=old.Rows.find(o=>o.Device===r.Device)
    if(prior&&JSON.stringify(resourceWarnings(prior.Resources))!==JSON.stringify(resourceWarnings(r.Resources)))
      changes.push((r.Name||r.Device.slice(-6))+' 的资源提示已变化')
  }
  if(next.Digest!==old.Digest)changes.push('应用发布内容已更新')
  return changes
}
export function targetPolicy(text, defaults, editable){
  const allowed=text.split(/[,，、\n]/)
  if(allowed.length>80||new Set(allowed).size!==allowed.length||allowed.some(term=>
    !/^[a-z0-9 -]{1,40}$/.test(term)||!/[a-z0-9]/.test(term)||term!==term.trim()||term.includes('  '))){
    return {options:[],issue:'允许 1 至 80 个不同的英文目标词。每项 1 至 40 位，可含小写字母、数字、单个空格或连字符，不能有首尾空格。'}
  }
  if(!defaults.length||defaults.length>5||new Set(defaults).size!==defaults.length||!defaults.every(d=>allowed.includes(d))){
    return {options:allowed,issue:'请从允许列表中选择 1 至 5 个不同的默认目标。'}
  }
  return {options:allowed,targets:{allowed,default:defaults.join(','),editable}}
}
export function describeRelease(a){
  const f=a.Contract||{}, native=a.ID.split('p5-native-')[1]
  if(f.Runtime==='se7-review-v2')return '本地检测命中规则后经 VLM 复核。问题模板已锁定，现场仅可从预设选项中选择。需盒端 7.10.1 及以上。'
  if(f.Runtime==='se7-review-v1')return '本地检测命中规则后经 VLM 复核。须在现场授权向指定节点发图。'
  if(native?.startsWith('mix-'))return 'YOLOv5 或 SAM3 命中后经 VLM 复核。须在现场授权向指定节点发图。'
  if(a.Targets)return (native==='sam3-seg'?'分割轮廓':'检测目标')+' · 默认 '+a.Targets.default+'。'+
    (a.Targets.editable?'允许现场从 '+a.Targets.allowed.length+' 个词中选 1 至 5 个。':'默认目标已锁定。')+'需盒端 7.10.1。'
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
  if(JSON.stringify(a.Targets)!==JSON.stringify(b.Targets))rows.push(a.Targets?
    '已调整目标词范围，默认 '+a.Targets.default+'，'+(a.Targets.editable?'仅允许现场选用清单内目标':'现场锁定'):'已取消目标词限制')
  if(a.Chip!==b.Chip)rows.push('适配芯片 '+b.Chip+' → '+a.Chip)
  if(JSON.stringify(a.Models)!==JSON.stringify(b.Models))rows.push('模型依赖已变化')
  if(!rows.length)rows.push(a.Contract.Digest===b.Contract.Digest?'主要配置一致':'发布内容已更新，模型编号和开放参数保持一致')
  return rows
}
