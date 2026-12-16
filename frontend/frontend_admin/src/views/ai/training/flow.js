export const steps = ['上传数据','标注与构建','模型训练','模型评估','部署模型']
export const statusLabel = {
  pending:'待启动', running:'训练中', cancelling:'取消中', done:'已完成', failed:'训练失败', cancelled:'已取消',
}
export function maxStep(dataset, job, dirty) {
  if (!dataset) return 0
  if (dirty || dataset.status !== 'ready') return 1
  if (job?.datasetId !== dataset.id || job.status !== 'done' || !job.outputWeightPath) return 2
  return 3
}
export function scores(values = {}) {
  return [
    ['mAP50','metrics/mAP50(B)','mAP50'],['mAP50–95','metrics/mAP50-95(B)','mAP50-95'],
    ['精确率','metrics/precision(B)','precision'],['召回率','metrics/recall(B)','recall'],
  ].map(([label,key,alias]) => {
    const n = values?.[key] ?? values?.[alias]
    return [label,n!=null && Number.isFinite(Number(n)) ? Number(n).toFixed(4) : '—']
  })
}
