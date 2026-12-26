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
