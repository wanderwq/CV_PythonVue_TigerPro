export const sopMenu = {path:'/ai/sop', name:'SOP', icon:'List', alias:'工位 SOP 包装齐套 生产统计'}

// Shared by the router, the sidebar and the read-only member preview.
export function customerLinks(p) {
  const items = [{path:'/enterprise', name:p.reset?'首次登录':p.manager?'企业管理':'我的工作台',icon:'OfficeBuilding'}]
  if (p.reset || p.enabled===false) return items
  const has = key => p.features.includes(key)
  function add(path,name,icon,query) { items.push({path:'/ai/'+path,name,icon,query}) }
  if(has('events')) add('events','安防告警','Bell')
  if(has('sop')) items.push(sopMenu)
  if(has('apps')) {
    add('applications','应用中心','Grid')
  }
  if(['data','annotate','train'].some(has))add('training','训练与数据','FolderOpened',{tab:has('data')?'dataset':has('annotate')?'annotate':'job'})
  if(has('data')||has('train'))add('projects','项目与数据版本','FolderOpened')
  if(has('train'))add('builds','模型训练与构建','TrendCharts')
  if(['pt','onnx','train','data','apps','deliver'].some(has))add('resources','资源中心','Files')
  if(has('devices'))add('edge-devices','盒子管理','Monitor')
  if(has('deliver'))add('edge-deploy','应用下发','Promotion')
  if(p.manager)add('edge-licenses','套餐与用量','Key')
  return items
}
