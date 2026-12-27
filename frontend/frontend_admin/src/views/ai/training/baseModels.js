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

// Count completed compiler stages, not an estimate of elapsed time.
export function chipProgress(run){
  if(run.plan.target!=='BM1684X')return null
  if(run.evidence.bmodel)return {done:4,message:'已就绪'}
  const names=['校验模型文件','转换检测模型','生成芯片文件','核对芯片和输入输出']
  const stage=['verify','model_transform','model_deploy','inspect'].indexOf(run.evidence.chipStage)
  if(run.state==='queued')return {done:0,message:'等待调度'}
  if(stage<0)return null
  return {done:stage,message:names[stage]+(run.state==='compile_failed'||run.state==='failed'?'未完成':'中')}
}
