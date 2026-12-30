// Keep the SOP beside the field contract. The preview digest and saved draft cover both.
export function versionDraft(row) {
  if(row.sop)return {fields: row.fields, sop: row.sop}
  if(row.verification)return {fields:row.fields, verification:row.verification}
  return {fields: row.fields}
}

export const roles = [
  ['open', '开箱入位'], ['main', '主件'], ['kit', '配件包'], ['manual', '说明书'],
  ['closed', '合盖'], ['label', '标签'], ['empty', '空槽']
]

export function mapIssue(sop, labels) {
  if (!sop) return ''
  if (!labels?.length) return '无法读取该版本的模型类别，请核对检测节点、构建和模型授权。'
  const assigned = new Set()
  for (const [key,title] of roles) {
    const value = sop.labels[key]
    if (!value || !labels.includes(value)) return '请为“' + title + '”选择当前模型的类别。'
    if (assigned.has(value)) return '“' + title + '”与其他工步重复绑定，请调整类别。'
    assigned.add(value)
  }
  return ''
}

export function sequence(sop) {
  const manual = sop.optionalManual ? '说明书（可选）' : '说明书'
  const middle = sop.order === 'either' ? ['配件包 / ' + manual + ' · 可换序']
      : sop.order === 'kit-first' ? ['配件包', manual] : [manual, '配件包']
  return ['开箱入位', '主件', ...middle, '合盖', '贴标', '出件']
}

export const timeFields = [
  ['stableMs', '稳定时长（毫秒）', 200, 3000],
  ['stepSeconds', '单步时限（秒）', 1, 3600],
  ['cycleSeconds', '整轮时限（秒）', 1, 86400]
]

export function timeIssue(sop) {
  if (!sop) return ''
  for (const [key, title, min, max] of timeFields) {
    if (!Number.isInteger(sop[key]) || sop[key] < min || sop[key] > max)
      return title + '须为 ' + min + ' 至 ' + max + ' 的整数。'
  }
  return ''
}
