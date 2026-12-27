export const metricNames={
  cameras:'机位数', hours:'有效相机小时', events:'真实事件', recall:'召回率', falsePerDay:'误报 / 相机日', p95:'本地延迟 P95（秒）',
  segments:'计数片段',mae:'平均绝对误差',wrongDirection:'方向错误',missed:'漏报',false:'误报',offlineSeconds:'离线秒数',emptySegments:'零目标片段'
}
export function format(key,n){
  if(n==null)return '无法计算'
  if(key==='recall')return Number((n*100).toFixed(2))+'%'
  return String(Number(n.toFixed(3)))
}
export function reasons(blocked){
  return blocked.map(k=>metricNames[k]?metricNames[k]+'未达标':k).join('、')
}
