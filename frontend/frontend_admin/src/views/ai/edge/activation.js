export function onlineCodeHint(value) {
  const code = String(value ?? '').trim()
  if (!code) return '请在盒端「应用与授权」复制设备注册码。'
  if (/^C4-/i.test(code)) return '这是套餐授权码，请到「套餐与用量」激活。'
  if (code.startsWith('{')) return '申请文件请在「离线激活」中选择并上传。'
  if (!/^PAIR-[0-9a-fA-F]{32}$/.test(code)) return '请完整复制以 PAIR- 开头的设备注册码，保留原来的大小写。'
  return ''
}

// Only show guidance. Never interpolate response data or echo a code into an alert.
export function activationFailure(status, message, offline) {
  if (!status || status >= 500) {
    return '尚未确认提交结果。请先查看下方操作记录，若已有激活订单，请等待回执，避免重复提交。'
  }
  if (status === 403) return '请联系管理员核对当前项目的设备管理权限和盒子归属。'
  if (/未完成订单|上一次操作/.test(message)) return '请先查看这台设备的操作记录，完成原订单或上传离线回执。'
  if (/注册码|配对码|申请与设备|申请已过期/.test(message)) {
    return offline ? '请在同一台盒子重新导出申请文件并上传。若仍失败，请管理员检查设备是否被冻结。'
      : '回到盒端「应用与授权」，确认已连上此云平台，等注册码登记成功后重新复制。无法联网时可用离线激活。若仍失败，请管理员核查冻结状态。'
  }
  return '请按提示核对套餐剩余额度、设备名称和分组后重试。'
}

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
