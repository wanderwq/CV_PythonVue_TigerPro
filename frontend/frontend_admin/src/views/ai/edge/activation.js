export function parseClaim(raw){
  const {code,application}=JSON.parse(raw)
  if(typeof code!=='string'||!/^PAIR-[0-9a-fA-F]{32}$/.test(code)||
      !application||typeof application.certificate!=='string'||!application.certificate.trim()||
      typeof application.packet!=='string'||!application.packet.trim()||
      Object.keys(application).length!==2)throw Error('请选择盒端导出的离线申请文件')
  return {device:code,application}
}

export function deviceUsage(apps,usage){
  const entries=Object.values(apps||{})
  const allocated=entries.reduce((n,a)=>n+a.Streams,0)
  const used=entries.reduce((n,a)=>n+usage(a.ID),0)
  const models=new Set(entries.flatMap(a=>a.Models)).size
  return {allocated,used,models}
}

export function taskDisplay(task,status,online,now){
  const detail=status.taskStatus?.[task.ID]
  const waiting={scheduled:'等待运行时段',loading:'加载模型中',recovering:'自动重试中',reconnecting:'画面中断，正在重连',stopping:'正在停止，等待释放资源',waiting:'等待运行'}
  const phase=detail?.phase
  const pending=Object.hasOwn(waiting,phase)
  const enabled=task.Running||pending||phase==='running'
  const last=detail?detail.lastFrame:status.lastFrame
  const fresh=last>0&&now>=last-3&&now-last<12&&status.frames?.[task.ID]
  const plan=detail?.begin&&detail?.end?detail.begin+' – '+detail.end+(detail.end<detail.begin?'（次日）':''):''
  let label='已停止'
  if(!online)label='状态未知'
  else if(pending)label=waiting[phase]
  else if(phase==='error')label='任务异常'
  else if(enabled)label=fresh&&!status.error?'推理中 · '+status.frames[task.ID]+' 帧':'等待有效帧'
  return {enabled,label,plan}
}
