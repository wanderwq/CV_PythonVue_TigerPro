// Drafts are hints, not permissions. Only restore identifiers in this user/project.
const storageKey=(store,customer,project)=>['delivery-v48',store.userInfo?.id,customer,project].join('/')
export function readDraft(store,customer,project){
  try{
    const d=JSON.parse(sessionStorage.getItem(storageKey(store,customer,project)))
    return d&&typeof d.app==='string'&&Number.isSafeInteger(d.version)&&Array.isArray(d.targets)&&d.allocation ? d : null
  }catch{return null}
}
export function writeDraft(store,customer,project,d){
  try{
    const k=storageKey(store,customer,project)
    if(!d)sessionStorage.removeItem(k)
    else sessionStorage.setItem(k,JSON.stringify(d))
  }catch{ /* Continue in memory when session storage is disabled. */ }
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
